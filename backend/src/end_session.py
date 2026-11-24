"""POST /sessions/{id}/end — user pressed Stop. Body: {"totalChunks": N}."""

from common import (EMPTY, PARTIAL, RECORDING, ConditionFailed, body, enqueue_merge, error, log,
                    now, path_param, reopen, respond, session_summary, sessions, user_id)
from video import is_complete


def handler(event, context):
    uid = user_id(event)
    sid = path_param(event, "id")
    try:
        total = int(body(event)["totalChunks"])
    except (KeyError, TypeError, ValueError):
        return error(400, "totalChunks (integer) is required")
    if total < 0:
        return error(400, "totalChunks must be >= 0")

    try:
        item = sessions.update_item(
            Key={"userId": uid, "sessionId": sid},
            UpdateExpression="SET expectedChunks = :t, endedAt = :now",
            ConditionExpression="attribute_exists(userId)",
            ExpressionAttributeValues={":t": total, ":now": now()},
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ConditionFailed:
        return error(404, "session not found")

    status = item["status"]
    received = item.get("receivedChunks") or set()

    if total == 0 and not received and status == RECORDING:
        # Stopped before any chunk was recorded: nothing to merge.
        try:
            sessions.update_item(
                Key={"userId": uid, "sessionId": sid},
                UpdateExpression="SET #s = :empty REMOVE activeFlag",
                ConditionExpression="#s = :rec",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":empty": EMPTY, ":rec": RECORDING},
            )
            item["status"] = EMPTY
        except ConditionFailed:
            pass
    elif is_complete(received, total):
        if status == RECORDING:
            enqueue_merge(uid, sid, "end-complete")
        elif status == PARTIAL and reopen(uid, sid, PARTIAL):
            # The sweeper merged early (slow network); now everything is here.
            enqueue_merge(uid, sid, "end-complete-after-partial")
    else:
        log.info("session %s ended; waiting for %d more chunk(s)", sid, total - len(received))

    return respond(200, session_summary(item))
