"""POST /sessions/{id}/chunks/{n}/url — presigned S3 PUT URL for one chunk.

The phone uploads the video bytes straight to S3; they never pass through
API Gateway or Lambda.
"""

from common import BUCKET, UPLOAD_URL_EXPIRES, error, path_param, respond, s3, sessions, user_id
from video import chunk_key

MAX_CHUNKS = 99999


def handler(event, context):
    uid = user_id(event)
    sid = path_param(event, "id")
    try:
        n = int(path_param(event, "n"))
    except (TypeError, ValueError):
        return error(400, "chunk number must be an integer")
    if not 1 <= n <= MAX_CHUNKS:
        return error(400, f"chunk number must be 1..{MAX_CHUNKS}")

    # Key includes userId, so a user can only ever see their own sessions.
    item = sessions.get_item(Key={"userId": uid, "sessionId": sid},
                             ProjectionExpression="#s",
                             ExpressionAttributeNames={"#s": "status"}).get("Item")
    if not item:
        return error(404, "session not found")
    if item["status"] == "FAILED":
        return error(409, "session failed permanently")
    if item["status"] == "DELETING":
        return error(404, "session not found")

    key = chunk_key(uid, sid, n)
    url = s3.generate_presigned_url(
        "put_object",
        Params={"Bucket": BUCKET, "Key": key, "ContentType": "video/mp4"},
        ExpiresIn=UPLOAD_URL_EXPIRES,
    )
    return respond(200, {
        "url": url,
        "method": "PUT",
        "headers": {"Content-Type": "video/mp4"},
        "key": key,
        "expiresIn": UPLOAD_URL_EXPIRES,
    })
