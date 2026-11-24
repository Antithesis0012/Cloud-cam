"""EventBridge rate(1 minute) — merge sessions that went quiet.

Covers: phone died, app killed, or Stop pressed but some chunks never arrived.
Reads only the sparse ActiveSessions index (sessions still RECORDING).
"""

from boto3.dynamodb.conditions import Key

from common import IDLE_TIMEOUT_SECONDS, enqueue_merge, log, now, sessions


def handler(event, context):
    cutoff = now() - IDLE_TIMEOUT_SECONDS
    queued = 0
    kwargs = {
        "IndexName": "ActiveSessions",
        "KeyConditionExpression": Key("activeFlag").eq("1") & Key("lastChunkAt").lt(cutoff),
        "ProjectionExpression": "userId, sessionId",
    }
    while True:
        res = sessions.query(**kwargs)
        for item in res["Items"]:
            # Duplicate messages are safe: the merge lock only lets one run.
            enqueue_merge(item["userId"], item["sessionId"], "idle-timeout")
            queued += 1
        if "LastEvaluatedKey" not in res:
            break
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]
    log.info("sweeper queued %d idle session(s)", queued)
    return {"queued": queued}
