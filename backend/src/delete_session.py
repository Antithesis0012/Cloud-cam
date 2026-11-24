"""DELETE /sessions/{id} — permanently delete a recording (chunks, video, metadata).

Active sessions (RECORDING / MERGING) cannot be deleted: wait until merged.
"""

from common import (BUCKET, MERGING, RECORDING, ConditionFailed, error, log, path_param, respond,
                    s3, sessions, user_id)

DELETING = "DELETING"


def _delete_prefix(prefix: str) -> int:
    deleted = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:  # up to 1000 per page = per delete_objects call
            s3.delete_objects(Bucket=BUCKET, Delete={"Objects": keys, "Quiet": True})
            deleted += len(keys)
    return deleted


def handler(event, context):
    uid = user_id(event)
    sid = path_param(event, "id")
    key = {"userId": uid, "sessionId": sid}

    # Mark first, so a merge or late chunk can't revive it while files are removed.
    try:
        sessions.update_item(
            Key=key,
            UpdateExpression="SET #s = :del REMOVE activeFlag",
            ConditionExpression="attribute_exists(userId) AND NOT #s IN (:rec, :merging)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":del": DELETING, ":rec": RECORDING, ":merging": MERGING},
        )
    except ConditionFailed:
        item = sessions.get_item(Key=key, ProjectionExpression="#s",
                                 ExpressionAttributeNames={"#s": "status"}).get("Item")
        if not item:
            return error(404, "session not found")
        return error(409, "recording is still in progress; delete it after it has been merged")

    files = _delete_prefix(f"raw/{uid}/{sid}/") + _delete_prefix(f"final/{uid}/{sid}/")
    sessions.delete_item(Key=key)
    log.info("deleted session %s (%d files)", sid, files)
    return respond(200, {"deleted": sid, "filesDeleted": files})
