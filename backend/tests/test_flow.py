"""End-to-end backend flow against mocked AWS (moto) + real local ffmpeg."""

import json
import os
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401
from helpers import make_chunk
from video import chunk_key as video_chunk_key

os.environ.update({
    "AWS_DEFAULT_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test",
    "BUCKET": "ecc-videos-test", "SESSIONS_TABLE": "ecc-sessions", "CONTACTS_TABLE": "ecc-contacts",
    "STACK_NAME": "ecc", "IDLE_TIMEOUT_SECONDS": "60",
})

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

MOCK = mock_aws()


def setUpModule():
    global common, start_session, upload_url, end_session, sessions_read, contacts, on_chunk, sweeper, merge, delete_session
    MOCK.start()
    ddb = boto3.client("dynamodb")
    ddb.create_table(
        TableName="ecc-sessions", BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": a, "AttributeType": t} for a, t in
                              [("userId", "S"), ("sessionId", "S"), ("activeFlag", "S"), ("lastChunkAt", "N")]],
        KeySchema=[{"AttributeName": "userId", "KeyType": "HASH"}, {"AttributeName": "sessionId", "KeyType": "RANGE"}],
        GlobalSecondaryIndexes=[{"IndexName": "ActiveSessions", "Projection": {"ProjectionType": "KEYS_ONLY"},
                                 "KeySchema": [{"AttributeName": "activeFlag", "KeyType": "HASH"},
                                               {"AttributeName": "lastChunkAt", "KeyType": "RANGE"}]}])
    ddb.create_table(
        TableName="ecc-contacts", BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": "userId", "AttributeType": "S"},
                              {"AttributeName": "contactEmail", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "userId", "KeyType": "HASH"}, {"AttributeName": "contactEmail", "KeyType": "RANGE"}])
    boto3.client("s3").create_bucket(Bucket="ecc-videos-test")
    os.environ["MERGE_QUEUE_URL"] = boto3.client("sqs").create_queue(QueueName="ecc-merge")["QueueUrl"]

    import common, start_session, upload_url, end_session, sessions_read, contacts, on_chunk, sweeper, merge, delete_session  # noqa


def tearDownModule():
    MOCK.stop()


# ---------- helpers ----------

def api(fn, uid="user-a", method="POST", path=None, body=None, qs=None):
    event = {"requestContext": {"authorizer": {"jwt": {"claims": {"sub": uid, "email": f"{uid}@x.com"}}},
                                "http": {"method": method}},
             "pathParameters": path, "body": json.dumps(body) if body is not None else None,
             "queryStringParameters": qs}
    res = fn.handler(event, None)
    return res["statusCode"], json.loads(res["body"])


def drain_queue():
    sqs = boto3.client("sqs")
    msgs = []
    while True:
        r = sqs.receive_message(QueueUrl=os.environ["MERGE_QUEUE_URL"], MaxNumberOfMessages=10)
        if not r.get("Messages"):
            return msgs
        for m in r["Messages"]:
            msgs.append(json.loads(m["Body"]))
            sqs.delete_message(QueueUrl=os.environ["MERGE_QUEUE_URL"], ReceiptHandle=m["ReceiptHandle"])


def run_merges():
    for m in drain_queue():
        merge.handler({"Records": [{"body": json.dumps(m)}]}, None)


class Flow(unittest.TestCase):
    def setUp(self):
        drain_queue()
        self.tmp = tempfile.mkdtemp()
        self.chunk = make_chunk(os.path.join(self.tmp, "c.mp4"))

    def start(self, uid="user-a"):
        code, out = api(start_session, uid, body={"location": {"lat": 23.02, "lng": 72.57}})
        self.assertEqual(code, 201)
        return out["sessionId"]

    def upload(self, sid, n, uid="user-a", fire_event=True):
        code, out = api(upload_url, uid, path={"id": sid, "n": str(n)})
        self.assertEqual(code, 200, out)
        boto3.client("s3").upload_file(self.chunk, "ecc-videos-test", out["key"])
        if fire_event:
            on_chunk.handler({"Records": [{"s3": {"object": {"key": out["key"]}}}]}, None)
        return out["key"]

    def get(self, sid, uid="user-a"):
        return api(sessions_read, uid, method="GET", path={"id": sid})

    def sweep(self, seconds_later=120):
        with mock.patch.object(sweeper, "now", return_value=common.now() + seconds_later):
            return sweeper.handler({}, None)

    # ---------- scenarios ----------

    def test_normal_stop_merges_complete(self):
        sid = self.start()
        for n in (1, 2, 3):
            self.upload(sid, n)
        self.assertEqual(drain_queue(), [])          # not queued before Stop
        code, out = api(end_session, path={"id": sid}, body={"totalChunks": 3})
        self.assertEqual(code, 200)
        msgs = drain_queue()
        self.assertEqual(len(msgs), 1)
        merge.handler({"Records": [{"body": json.dumps(msgs[0])}]}, None)
        _, s = self.get(sid)
        self.assertEqual(s["status"], "COMPLETE")
        self.assertEqual(s["gaps"], [])
        self.assertAlmostEqual(s["durationSeconds"], 6.0, delta=0.3)
        self.assertTrue(s["videoUrl"])

    def test_stop_before_last_chunks_arrive(self):
        sid = self.start()
        self.upload(sid, 1)
        api(end_session, path={"id": sid}, body={"totalChunks": 2})
        self.assertEqual(drain_queue(), [])          # still waiting for chunk 2
        self.upload(sid, 2)                          # slow network: arrives after Stop
        run_merges()
        self.assertEqual(self.get(sid)[1]["status"], "COMPLETE")

    def test_phone_dies_sweeper_makes_partial(self):
        sid = self.start()
        self.upload(sid, 1)
        self.upload(sid, 2)
        self.assertEqual(self.sweep(seconds_later=10)["queued"], 0)   # not idle yet
        self.assertGreaterEqual(self.sweep()["queued"], 1)
        run_merges()
        _, s = self.get(sid)
        self.assertEqual(s["status"], "PARTIAL")     # never got a Stop
        self.assertEqual(s["receivedChunks"], 2)
        self.assertAlmostEqual(s["durationSeconds"], 4.0, delta=0.3)

    def test_late_chunk_reopens_and_remerges(self):
        sid = self.start()
        self.upload(sid, 1)
        self.sweep(); run_merges()
        self.assertEqual(self.get(sid)[1]["status"], "PARTIAL")
        self.upload(sid, 2)                          # phone back online
        self.assertEqual(self.get(sid)[1]["status"], "RECORDING")
        self.sweep(); run_merges()
        _, s = self.get(sid)
        self.assertEqual(s["status"], "PARTIAL")
        self.assertAlmostEqual(s["durationSeconds"], 4.0, delta=0.3)
        api(end_session, path={"id": sid}, body={"totalChunks": 2})   # app finally sends Stop
        run_merges()
        self.assertEqual(self.get(sid)[1]["status"], "COMPLETE")

    def test_gap_recorded(self):
        sid = self.start()
        self.upload(sid, 1)
        self.upload(sid, 3)
        api(end_session, path={"id": sid}, body={"totalChunks": 3})
        self.sweep(); run_merges()
        _, s = self.get(sid)
        self.assertEqual(s["status"], "PARTIAL")
        self.assertEqual(s["gaps"], [2])

    def test_duplicate_s3_event_and_merge_lock(self):
        sid = self.start()
        key = self.upload(sid, 1)
        on_chunk.handler({"Records": [{"s3": {"object": {"key": key}}}]}, None)   # duplicate
        self.assertEqual(self.get(sid)[1]["receivedChunks"], 1)
        api(end_session, path={"id": sid}, body={"totalChunks": 1})
        msgs = drain_queue()
        for _ in range(2):                           # same job delivered twice
            merge.handler({"Records": [{"body": json.dumps(msgs[0])}]}, None)
        self.assertEqual(self.get(sid)[1]["status"], "COMPLETE")

    def test_chunk_during_merge_marks_dirty(self):
        sid = self.start()
        self.upload(sid, 1)
        real_build = merge._build

        def build_and_receive(uid, s, expected):
            out = real_build(uid, s, expected)
            if s == sid:
                self.upload(sid, 2)                  # arrives while this session is merging
            return out
        with mock.patch.object(merge, "_build", side_effect=build_and_receive):
            self.sweep(); run_merges()
        self.assertEqual(self.get(sid)[1]["status"], "RECORDING")   # will be merged again
        self.sweep(); run_merges()
        self.assertAlmostEqual(self.get(sid)[1]["durationSeconds"], 4.0, delta=0.3)

    def test_no_chunks_stop_is_empty(self):
        sid = self.start()
        api(end_session, path={"id": sid}, body={"totalChunks": 0})
        self.assertEqual(self.get(sid)[1]["status"], "EMPTY")

    def test_merge_failure_retries_then_fails(self):
        sid = self.start()
        self.upload(sid, 1)
        with mock.patch.object(merge, "merge_chunks", side_effect=RuntimeError("boom")):
            for attempt in range(3):
                self.sweep()
                with self.assertRaises(RuntimeError):
                    run_merges()
        self.assertEqual(self.get(sid)[1]["status"], "FAILED")
        self.assertEqual(self.sweep()["queued"], 0)  # no endless retries

    def test_users_are_isolated(self):
        sid = self.start("user-a")
        self.assertEqual(self.get(sid, uid="user-b")[0], 404)
        self.assertEqual(api(upload_url, "user-b", path={"id": sid, "n": "1"})[0], 404)
        self.assertNotIn(sid, [s["sessionId"] for s in api(sessions_read, "user-b", method="GET")[1]["sessions"]])

    def test_bad_input(self):
        sid = self.start()
        self.assertEqual(api(upload_url, path={"id": sid, "n": "0"})[0], 400)
        self.assertEqual(api(upload_url, path={"id": sid, "n": "abc"})[0], 400)
        self.assertEqual(api(end_session, path={"id": sid}, body={})[0], 400)
        self.assertEqual(api(end_session, path={"id": "nope"}, body={"totalChunks": 1})[0], 404)

    def test_contacts_and_sos_alert(self):
        uid = "user-c"
        code, out = api(contacts, uid, body={"email": "Mom@Example.com", "name": "Mom"})
        self.assertEqual(code, 201)
        self.assertEqual(out["email"], "mom@example.com")
        self.assertEqual(api(contacts, uid, body={"email": "bad"})[0], 400)
        _, listed = api(contacts, uid, method="GET")
        self.assertEqual([c["email"] for c in listed["contacts"]], ["mom@example.com"])
        _, started = api(start_session, uid, body={})
        self.assertTrue(started["contactsAlerted"])
        self.assertEqual(api(contacts, uid, method="DELETE", path={"email": "mom%40example.com"})[0], 200)
        self.assertEqual(api(contacts, uid, method="GET")[1]["contacts"], [])

    def test_history_newest_first_and_chunk_urls(self):
        first, second = self.start("user-h"), self.start("user-h")
        self.upload(second, 1, uid="user-h")
        _, hist = api(sessions_read, "user-h", method="GET")
        self.assertEqual([s["sessionId"] for s in hist["sessions"]], [second, first])
        _, s = api(sessions_read, "user-h", method="GET", path={"id": second}, qs={"includeChunks": "true"})
        self.assertEqual([c["n"] for c in s["chunks"]], [1])

    # ---------- delete ----------

    def _objects(self, uid, sid):
        s3 = boto3.client("s3")
        return [o["Key"] for p in ("raw", "final")
                for o in s3.list_objects_v2(Bucket="ecc-videos-test", Prefix=f"{p}/{uid}/{sid}/").get("Contents", [])]

    def test_delete_removes_everything(self):
        sid = self.start()
        self.upload(sid, 1)
        self.upload(sid, 2)
        api(end_session, path={"id": sid}, body={"totalChunks": 2})
        run_merges()
        self.assertEqual(len(self._objects("user-a", sid)), 3)          # 2 chunks + final video
        code, out = api(delete_session, method="DELETE", path={"id": sid})
        self.assertEqual(code, 200)
        self.assertEqual(out["filesDeleted"], 3)
        self.assertEqual(self._objects("user-a", sid), [])
        self.assertEqual(self.get(sid)[0], 404)
        self.assertEqual(api(delete_session, method="DELETE", path={"id": sid})[0], 404)

    def test_delete_blocked_while_recording(self):
        sid = self.start()
        self.upload(sid, 1)
        self.assertEqual(api(delete_session, method="DELETE", path={"id": sid})[0], 409)
        self.assertEqual(self.get(sid)[1]["status"], "RECORDING")      # untouched

    def test_delete_other_users_session_is_404(self):
        sid = self.start("user-a")
        api(end_session, "user-a", path={"id": sid}, body={"totalChunks": 0})
        self.assertEqual(api(delete_session, "user-b", method="DELETE", path={"id": sid})[0], 404)
        self.assertEqual(self.get(sid)[0], 200)

    def test_late_chunk_after_delete_is_cleaned_up(self):
        sid = self.start()
        self.upload(sid, 1)
        api(end_session, path={"id": sid}, body={"totalChunks": 1})
        run_merges()
        api(delete_session, method="DELETE", path={"id": sid})
        key = video_chunk_key("user-a", sid, 2)
        boto3.client("s3").upload_file(self.chunk, "ecc-videos-test", key)   # stray upload
        on_chunk.handler({"Records": [{"s3": {"object": {"key": key}}}]}, None)
        self.assertEqual(self._objects("user-a", sid), [])


if __name__ == "__main__":
    unittest.main()
