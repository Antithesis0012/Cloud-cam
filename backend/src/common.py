"""Shared helpers for all Lambda functions."""

import base64
import json
import logging
import os
import time
from decimal import Decimal

import boto3
from botocore.config import Config

log = logging.getLogger()
log.setLevel(logging.INFO)

BUCKET = os.environ["BUCKET"]
SESSIONS_TABLE = os.environ["SESSIONS_TABLE"]
CONTACTS_TABLE = os.environ["CONTACTS_TABLE"]
MERGE_QUEUE_URL = os.environ["MERGE_QUEUE_URL"]
STACK_NAME = os.environ.get("STACK_NAME", "ecc")
IDLE_TIMEOUT_SECONDS = int(os.environ.get("IDLE_TIMEOUT_SECONDS", "60"))

UPLOAD_URL_EXPIRES = 900      # 15 min for chunk uploads
VIEW_URL_EXPIRES = 3600       # 1 h for in-app playback
TOPIC_SK = "#TOPIC"           # Contacts-table item holding the user's SNS topic

# Session states
RECORDING, MERGING, COMPLETE, PARTIAL, EMPTY, FAILED = (
    "RECORDING", "MERGING", "COMPLETE", "PARTIAL", "EMPTY", "FAILED")
FINAL_STATES = (COMPLETE, PARTIAL, EMPTY)

s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
sqs = boto3.client("sqs")
sns = boto3.client("sns")
_ddb = boto3.resource("dynamodb")
sessions = _ddb.Table(SESSIONS_TABLE)
contacts = _ddb.Table(CONTACTS_TABLE)
ConditionFailed = _ddb.meta.client.exceptions.ConditionalCheckFailedException


def now() -> int:
    return int(time.time())


# ---------- HTTP API helpers ----------

def _plain(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    if isinstance(o, set):
        return sorted(_plain(x) for x in o)
    raise TypeError(f"not serializable: {type(o)}")


def respond(status: int, body) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body, default=_plain),
    }


def error(status: int, message: str) -> dict:
    return respond(status, {"error": message})


def claims(event) -> dict:
    return event["requestContext"]["authorizer"]["jwt"]["claims"]


def user_id(event) -> str:
    return claims(event)["sub"]


def path_param(event, name):
    return (event.get("pathParameters") or {}).get(name)


def body(event) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


# ---------- Session helpers ----------

def session_summary(item: dict) -> dict:
    received = item.get("receivedChunks") or set()
    return {
        "sessionId": item["sessionId"],
        "status": item["status"],
        "startedAt": item.get("startedAt"),
        "endedAt": item.get("endedAt"),
        "lastChunkAt": item.get("lastChunkAt"),
        "location": item.get("location"),
        "receivedChunks": len(received),
        "expectedChunks": item.get("expectedChunks"),
        "gaps": item.get("gaps", []),
        "corruptChunks": item.get("corruptChunks", []),
        "durationSeconds": item.get("durationSeconds"),
        "hasVideo": bool(item.get("finalKey")),
    }


def enqueue_merge(uid: str, sid: str, reason: str):
    sqs.send_message(QueueUrl=MERGE_QUEUE_URL,
                     MessageBody=json.dumps({"userId": uid, "sessionId": sid, "reason": reason}))
    log.info("merge queued user=%s session=%s reason=%s", uid, sid, reason)


def reopen(uid: str, sid: str, from_status: str) -> bool:
    """Move a finished session back to RECORDING so it gets merged again."""
    try:
        sessions.update_item(
            Key={"userId": uid, "sessionId": sid},
            UpdateExpression="SET #s = :rec, activeFlag = :one",
            ConditionExpression="#s = :old",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":rec": RECORDING, ":one": "1", ":old": from_status},
        )
        return True
    except ConditionFailed:
        return False


def mark_dirty(uid: str, sid: str):
    """A chunk arrived while a merge was running; merge again afterwards."""
    try:
        sessions.update_item(
            Key={"userId": uid, "sessionId": sid},
            UpdateExpression="SET dirty = :t",
            ConditionExpression="#s = :merging",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":t": True, ":merging": MERGING},
        )
    except ConditionFailed:
        pass


# ---------- Contacts / SNS ----------

def user_topic_arn(uid: str):
    item = contacts.get_item(Key={"userId": uid, "contactEmail": TOPIC_SK}).get("Item")
    return item["topicArn"] if item else None


def notify_contacts(uid: str, subject: str, message: str):
    """Email the user's emergency contacts. Never raises (alerts are best effort)."""
    try:
        arn = user_topic_arn(uid)
        if not arn:
            log.info("user %s has no contacts topic; skipping alert", uid)
            return False
        sns.publish(TopicArn=arn, Subject=subject[:100], Message=message)
        return True
    except Exception:  # noqa: BLE001
        log.exception("failed to notify contacts for %s", uid)
        return False
