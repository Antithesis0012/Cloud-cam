"""S3 ObjectCreated (raw/*.mp4) — record that a chunk arrived.

Also decides whether a merge should start:
- Stop already pressed and every chunk is now in  -> queue merge now
- Session already merged (late chunk after reconnect/reboot) -> reopen it;
  the sweeper re-merges it after the idle timeout (batches several late chunks)
- Merge currently running -> mark dirty so it re-merges afterwards
"""

from urllib.parse import unquote_plus

from common import (BUCKET, FINAL_STATES, MERGING, RECORDING, ConditionFailed, enqueue_merge, log,
                    mark_dirty, now, reopen, s3, sessions)
from video import is_complete, parse_chunk_key


def handle_chunk(key: str):
    parsed = parse_chunk_key(key)
    if not parsed:
        log.warning("ignoring unexpected key %s", key)
        return
    uid, sid, n = parsed
    try:
        item = sessions.update_item(
            Key={"userId": uid, "sessionId": sid},
            UpdateExpression="ADD receivedChunks :nset SET lastChunkAt = :now",
            # Second condition makes duplicate S3 events harmless.
            ConditionExpression="attribute_exists(userId) AND NOT contains(receivedChunks, :n)",
            ExpressionAttributeValues={":nset": {n}, ":n": n, ":now": now()},
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ConditionFailed:
        if not sessions.get_item(Key={"userId": uid, "sessionId": sid},
                                 ProjectionExpression="userId").get("Item"):
            # Session was deleted (or never existed): don't keep stray video.
            s3.delete_object(Bucket=BUCKET, Key=key)
            log.info("removed orphan chunk %s", key)
        else:
            log.info("duplicate chunk event %s", key)
        return
    if item["status"] == "DELETING":
        s3.delete_object(Bucket=BUCKET, Key=key)
        return

    status = item["status"]
    log.info("chunk %d stored for session %s (status=%s, have=%d, expected=%s)",
             n, sid, status, len(item["receivedChunks"]), item.get("expectedChunks"))

    if status == MERGING:
        mark_dirty(uid, sid)
        return
    if status in FINAL_STATES:
        if not reopen(uid, sid, status):
            return
        log.info("late chunk reopened session %s (was %s)", sid, status)
        status = RECORDING
    if status == RECORDING and is_complete(item["receivedChunks"], item.get("expectedChunks")):
        enqueue_merge(uid, sid, "all-chunks-received")


def handler(event, context):
    for rec in event.get("Records", []):
        handle_chunk(unquote_plus(rec["s3"]["object"]["key"]))
