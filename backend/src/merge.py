"""SQS MergeQueue -> join a session's chunks into final/<user>/<session>/video.mp4.

Flow: lock session (RECORDING -> MERGING) -> download chunks -> FFmpeg ->
upload final video -> set COMPLETE / PARTIAL / EMPTY -> email contacts.
"""

import json
import os
import shutil
import tempfile
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor

from common import (BUCKET, COMPLETE, EMPTY, FAILED, MERGING, PARTIAL, RECORDING, ConditionFailed,
                    log, notify_contacts, now, s3, sessions)
from video import compute_gaps, final_key, merge_chunks, parse_chunk_key

MAX_ATTEMPTS = 3
STALE_LOCK_SECONDS = 330  # a little longer than the function timeout (300 s)
NOTIFY_URL_EXPIRES = 7 * 24 * 3600  # capped by the LabRole session lifetime in practice


def _lock(uid, sid):
    """Only one merge per session may run. Returns the session item or None."""
    t = now()
    try:
        return sessions.update_item(
            Key={"userId": uid, "sessionId": sid},
            UpdateExpression="SET #s = :merging, mergeStartedAt = :now, dirty = :f REMOVE activeFlag",
            ConditionExpression="#s = :rec OR (#s = :merging AND mergeStartedAt < :stale)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":merging": MERGING, ":rec": RECORDING, ":now": t,
                                       ":f": False, ":stale": t - STALE_LOCK_SECONDS},
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ConditionFailed:
        return None


def _list_chunks(uid, sid):
    chunks = {}
    prefix = f"raw/{uid}/{sid}/"
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            parsed = parse_chunk_key(obj["Key"])
            if parsed:
                chunks[parsed[2]] = obj["Key"]
    return chunks


def _build(uid, sid, expected):
    """Returns the attributes to store on the session."""
    chunks = _list_chunks(uid, sid)  # S3 is the source of truth, not the DynamoDB set
    if not chunks:
        return {"status": EMPTY, "gaps": compute_gaps([], expected)}

    nums = sorted(chunks)
    workdir = tempfile.mkdtemp(dir="/tmp")
    try:
        paths = [os.path.join(workdir, f"chunk_{n:05d}.mp4") for n in nums]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda kp: s3.download_file(BUCKET, kp[0], kp[1]),
                          [(chunks[n], p) for n, p in zip(nums, paths)]))

        out = os.path.join(workdir, "video.mp4")
        result = merge_chunks(paths, out, workdir)
        key = final_key(uid, sid)
        s3.upload_file(out, BUCKET, key, ExtraArgs={"ContentType": "video/mp4"})
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    gaps = compute_gaps(nums, expected)
    corrupt = [nums[i] for i in result["corrupt"]]
    complete = bool(expected) and not gaps and not corrupt
    return {
        "status": COMPLETE if complete else PARTIAL,
        "finalKey": key,
        "gaps": gaps,
        "corruptChunks": corrupt,
        "mergedChunks": len(result["merged"]),
        "durationSeconds": Decimal(str(result["duration"])),
        "reencoded": result["reencoded"],
    }


def _finish(uid, sid, attrs):
    names = {"#s": "status"}
    values = {":merging": MERGING, ":now": now()}
    sets = ["mergedAt = :now", "mergeAttempts = :zero"]
    values[":zero"] = 0
    for i, (k, v) in enumerate(attrs.items()):
        names[f"#a{i}"] = k
        values[f":v{i}"] = v
        sets.append(f"#a{i} = :v{i}")
    item = sessions.update_item(
        Key={"userId": uid, "sessionId": sid},
        UpdateExpression="SET " + ", ".join(sets),
        ConditionExpression="#s = :merging",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
        ReturnValues="ALL_NEW",
    )["Attributes"]
    if item.get("dirty"):
        # Chunks arrived cicd 7:33 16:57during the merge: go back to RECORDING so the
        # sweeper (or the completeness check) triggers another merge.
        sessions.update_item(
            Key={"userId": uid, "sessionId": sid},
            UpdateExpression="SET #s = :rec, activeFlag = :one, dirty = :f",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":rec": RECORDING, ":one": "1", ":f": False},
        )
        log.info("session %s got chunks during merge; re-queued via sweeper", sid)
    return item


def _fail(uid, sid, attempts):
    """Release the lock after an error. Give up after MAX_ATTEMPTS."""
    give_up = attempts >= MAX_ATTEMPTS
    sessions.update_item(
        Key={"userId": uid, "sessionId": sid},
        UpdateExpression=("SET #s = :st, mergeAttempts = :a" +
                          ("" if give_up else ", activeFlag = :one")),
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":st": FAILED if give_up else RECORDING, ":a": attempts,
                                   **({} if give_up else {":one": "1"})},
    )
    return give_up


def merge_session(uid, sid):
    item = _lock(uid, sid)
    if not item:
        log.info("session %s not mergeable right now (already merged or in progress)", sid)
        return
    expected = int(item["expectedChunks"]) if "expectedChunks" in item else None
    previous_video = bool(item.get("finalKey"))
    log.info("merging session %s (expected=%s)", sid, expected)

    try:
        attrs = _build(uid, sid, expected)
    except Exception:
        attempts = int(item.get("mergeAttempts", 0)) + 1
        gave_up = _fail(uid, sid, attempts)
        log.exception("merge failed for %s (attempt %d%s)", sid, attempts, ", giving up" if gave_up else "")
        raise  # lets SQS retry; after 3 receives the message goes to the DLQ (alarm)

    done = _finish(uid, sid, attrs)
    log.info("session %s -> %s %s", sid, attrs["status"],
             json.dumps({k: attrs[k] for k in ("gaps", "mergedChunks") if k in attrs}))

    if attrs["status"] != EMPTY:
        url = s3.generate_presigned_url("get_object",
                                        Params={"Bucket": BUCKET, "Key": attrs["finalKey"]},
                                        ExpiresIn=NOTIFY_URL_EXPIRES)
        missing = ""
        if attrs["gaps"] or attrs["corruptChunks"]:
            missing = (f"\nMissing chunks: {attrs['gaps'] or 'none'}; "
                       f"unreadable: {attrs['corruptChunks'] or 'none'}")
        verb = "updated" if previous_video else "ready"
        notify_contacts(
            uid,
            f"Emergency video {verb} ({attrs['status'].lower()})",
            f"The emergency recording is {verb}.\n"
            f"Status: {attrs['status']}  Duration: {attrs['durationSeconds']} s{missing}\n\n"
            f"Watch/download (link expires): {url}",
        )
    return done


def handler(event, context):
    for rec in event["Records"]:
        msg = json.loads(rec["body"])
        merge_session(msg["userId"], msg["sessionId"])
