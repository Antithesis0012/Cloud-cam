"""Emergency contacts, stored in DynamoDB and delivered through a per-user SNS topic.

GET    /contacts            list contacts and whether they confirmed the email
POST   /contacts            {"email": "...", "name": "..."} add (SNS sends a confirm email)
DELETE /contacts/{email}    remove
"""

import re
from urllib.parse import unquote

from boto3.dynamodb.conditions import Key

from common import (STACK_NAME, TOPIC_SK, body, contacts, error, log, path_param, respond, sns,
                    user_id, user_topic_arn)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_CONTACTS = 10


def _ensure_topic(uid):
    arn = user_topic_arn(uid)
    if arn:
        return arn
    # CreateTopic is idempotent for the same name.
    arn = sns.create_topic(Name=f"{STACK_NAME}-contacts-{uid}")["TopicArn"]
    contacts.put_item(Item={"userId": uid, "contactEmail": TOPIC_SK, "topicArn": arn})
    return arn


def _subscription_states(arn):
    states = {}
    for page in sns.get_paginator("list_subscriptions_by_topic").paginate(TopicArn=arn):
        for sub in page["Subscriptions"]:
            if sub["Protocol"] == "email":
                states[sub["Endpoint"].lower()] = sub["SubscriptionArn"]
    return states


def _items(uid):
    res = contacts.query(KeyConditionExpression=Key("userId").eq(uid))
    return [i for i in res["Items"] if i["contactEmail"] != TOPIC_SK]


def list_contacts(uid):
    items = _items(uid)
    arn = user_topic_arn(uid)
    states = _subscription_states(arn) if arn else {}
    return respond(200, {"contacts": [{
        "email": i["contactEmail"],
        "name": i.get("name"),
        "confirmed": states.get(i["contactEmail"], "PendingConfirmation") != "PendingConfirmation",
    } for i in items]})


def add_contact(uid, data):
    email = str(data.get("email", "")).strip().lower()
    if not EMAIL_RE.match(email):
        return error(400, "valid email is required")
    if len(_items(uid)) >= MAX_CONTACTS:
        return error(409, f"maximum {MAX_CONTACTS} contacts")
    arn = _ensure_topic(uid)
    sub_arn = sns.subscribe(TopicArn=arn, Protocol="email", Endpoint=email,
                            ReturnSubscriptionArn=True)["SubscriptionArn"]
    contacts.put_item(Item={"userId": uid, "contactEmail": email,
                            "name": str(data.get("name", ""))[:100], "subscriptionArn": sub_arn})
    log.info("contact added user=%s", uid)
    return respond(201, {"email": email, "confirmed": False,
                         "message": "AWS sent a confirmation email; the contact must click the link."})


def delete_contact(uid, email):
    email = unquote(email or "").strip().lower()
    item = contacts.get_item(Key={"userId": uid, "contactEmail": email}).get("Item")
    if not item or email == TOPIC_SK.lower():
        return error(404, "contact not found")
    try:
        sns.unsubscribe(SubscriptionArn=item["subscriptionArn"])
    except Exception:  # noqa: BLE001 - pending or already removed subscriptions
        log.warning("could not unsubscribe %s", item.get("subscriptionArn"))
    contacts.delete_item(Key={"userId": uid, "contactEmail": email})
    return respond(200, {"deleted": email})


def handler(event, context):
    uid = user_id(event)
    method = event["requestContext"]["http"]["method"]
    if method == "GET":
        return list_contacts(uid)
    if method == "POST":
        return add_contact(uid, body(event))
    if method == "DELETE":
        return delete_contact(uid, path_param(event, "email"))
    return error(405, "method not allowed")
