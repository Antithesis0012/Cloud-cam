"""POST /sessions — start an emergency recording session and alert contacts."""

import secrets
import time

from common import RECORDING, body, claims, error, log, notify_contacts, now, respond, sessions, user_id


def _location(data):
    loc = data.get("location") or {}
    try:
        lat, lng = float(loc["lat"]), float(loc["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    out = {"lat": str(lat), "lng": str(lng)}  # strings: DynamoDB has no float type
    if loc.get("accuracy") is not None:
        out["accuracy"] = str(loc["accuracy"])
    return out


def handler(event, context):
    uid = user_id(event)
    data = body(event)
    ts = now()
    # Time-ordered id so history sorts newest-first without an extra index.
    sid = f"{int(time.time() * 1000):013d}-{secrets.token_hex(4)}"
    location = _location(data)

    item = {
        "userId": uid,
        "sessionId": sid,
        "status": RECORDING,
        "activeFlag": "1",          # puts the session in the sparse ActiveSessions index
        "startedAt": ts,
        "lastChunkAt": ts,          # idle timer starts now, even before the first chunk
        "mergeAttempts": 0,
    }
    if location:
        item["location"] = location
    sessions.put_item(Item=item)
    log.info("session started user=%s session=%s", uid, sid)

    alerted = False
    if data.get("alert", True):
        who = claims(event).get("email") or "Your contact"
        where = (f"https://maps.google.com/?q={location['lat']},{location['lng']}"
                 if location else "location unavailable")
        alerted = notify_contacts(
            uid,
            "EMERGENCY: SOS triggered",
            f"{who} has triggered an emergency recording.\n\n"
            f"Time (UTC): {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ts))}\n"
            f"Location: {where}\n\n"
            "Video is being uploaded to the cloud. You will get another email when it is ready.",
        )

    return respond(201, {"sessionId": sid, "startedAt": ts, "contactsAlerted": alerted})
