"""GET /sessions and GET /sessions/{id} — recording history and playback links."""

from boto3.dynamodb.conditions import Key

from common import (BUCKET, VIEW_URL_EXPIRES, error, path_param, respond, s3, session_summary,
                    sessions, user_id)
from video import chunk_key


def _view_url(key):
    return s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key},
                                     ExpiresIn=VIEW_URL_EXPIRES)


def list_sessions(uid):
    res = sessions.query(KeyConditionExpression=Key("userId").eq(uid),
                         ScanIndexForward=False, Limit=50)
    return respond(200, {"sessions": [session_summary(i) for i in res["Items"]]})


def get_session(uid, sid, include_chunks):
    item = sessions.get_item(Key={"userId": uid, "sessionId": sid}).get("Item")
    if not item:
        return error(404, "session not found")
    out = session_summary(item)
    out["videoUrl"] = _view_url(item["finalKey"]) if item.get("finalKey") else None
    if include_chunks:
        # Lets the app play individual chunks before the merge finishes.
        out["chunks"] = [{"n": int(n), "url": _view_url(chunk_key(uid, sid, int(n)))}
                         for n in sorted(item.get("receivedChunks") or ())]
    return respond(200, out)


def handler(event, context):
    uid = user_id(event)
    sid = path_param(event, "id")
    if sid:
        qs = event.get("queryStringParameters") or {}
        return get_session(uid, sid, qs.get("includeChunks") == "true")
    return list_sessions(uid)
