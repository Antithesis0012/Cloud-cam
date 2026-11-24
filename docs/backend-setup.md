# Emergency Cloud Cam: Backend Setup Checklist

Environment: **AWS Academy Learner Lab**, region **us-east-1**, deployed with **AWS SAM** (CloudFormation).

Legend: 🤖 = automated by code (SAM template / script) · 👤 = manual step you perform · 🧪 = verification

---

## Can this be fully configured by code?

**Mostly, yes.** Every AWS resource (Cognito, API, Lambdas, S3, DynamoDB, SQS, SNS, EventBridge, CloudWatch) lives in one SAM template. On a new lab account:

1. Paste the new credentials (Phase 1)
2. Run one deploy script (Phase 3)
3. Rebuild the Flutter app, because the script writes the new API URL and Cognito IDs into the app config

### What code *cannot* do (always manual)
| Item | Why |
|---|---|
| Getting lab credentials | They come from the Learner Lab "AWS Details" panel and expire every session |
| Installing tools on your PC | One-time per machine |
| SNS email confirmations | AWS requires each recipient to click "Confirm subscription" |
| User accounts | A new lab means a new Cognito pool, so users sign up again |
| Old videos and data | They stay in the old account unless you copy them yourself (optional) |

### Account-specific values (handled automatically)
| Value | How the template handles it |
|---|---|
| LabRole ARN | `!Sub arn:aws:iam::${AWS::AccountId}:role/LabRole` |
| S3 bucket name (must be globally unique) | `ecc-videos-${AWS::AccountId}` |
| SAM deployment bucket | `sam deploy --resolve-s3` creates it |
| API URL, User Pool ID, Client ID | Stack Outputs, written into the Flutter config by a script |

---

## Phase 0: One-time PC setup 👤

- [x] Install **AWS CLI v2** (`sudo dnf install awscli2` or the official zip installer)
- [x] Install **AWS SAM CLI** (official Linux zip installer from AWS docs) (1.174.0, `/usr/local/bin/sam`)
- [x] Install a Python version that matches the Lambda runtime (see Phase 2), e.g. `sudo dnf install python3.13` (3.13.18 installed)
  - `sam build` needs the same Python version as the Lambda runtime. Lambda supports **3.14**, which matches your system Python (3.14.4), so 3.13 isn't strictly needed.
- [x] Verify: `aws --version` and `sam --version`

---

## Phase 1: Every lab session 👤

- [x] Learner Lab → **Start Lab** → wait for the green dot
- [x] **AWS Details** → **AWS CLI: Show** → copy the block
- [x] Paste into the project file `.aws/credentials`, replacing everything from `[default]` down (the folder is git-ignored)
- [x] `.aws/config` already has `region = us-east-1`
- Note: VS Code terminals use the project `.aws/` folder automatically (`.vscode/settings.json`). Open a **new** terminal after the first setup.
- [x] 🧪 `aws sts get-caller-identity` returns your account ID
- [ ] Note: credentials expire after the session (~4 h). Repeat this phase each time.

---

## Phase 2: Feasibility checks (once per new lab account) 🧪

These confirm the lab allows everything before we rely on it.

- [x] **Cognito User Pool**: verified via CLI. Created a pool (email sign-in), an app client (no secret, SRP + refresh flows) and a test user (FORCE_CHANGE_PASSWORD), then deleted them. ✅ Cognito works in this lab.
- [x] **Lambda runtime**: **Python 3.14** works (invoked: 3.14.10). Choose: **python3.14**
- [x] **arm64**: works (`aarch64` confirmed in the test function)
- [x] **LabRole** exists and Lambda, EventBridge, SQS, SNS, S3, CloudFormation and API Gateway can all use it (checked via CLI)
- Note: the lab already has its own CloudFormation stack (`c2317…`) and 5 Lambdas. **Don't touch them.**
- [x] **SAM full feasibility stack** (`ecc-feasibility`, deployed then deleted on 2026-11-22). Everything worked:
  - Cognito pool and client → HTTP API JWT authorizer (no token = 401, token = 200)
  - Presigned S3 PUT from Lambda → S3 event triggered the Lambda
  - DynamoDB put + sparse GSI query
  - SQS send → SQS event (MaximumConcurrency 2) triggered the Lambda
  - EventBridge `rate(1 minute)` triggered the Lambda
  - Lambda Layer readable at `/opt`, log group with 7-day retention, CloudWatch alarm → SNS created
  - Note: the `aws-sam-cli-managed-default` stack (SAM's deploy bucket) was left in place on purpose; real deploys reuse it
- [x] **SNS email**: OpsEmail subscription confirmed after the real deploy (Phase 4)
- [x] **SNS CreateTopic / Publish / DeleteTopic from Lambda**: works with LabRole

---

## Phase 3: Infrastructure created by the SAM template 🤖

Status: **written, tested locally and deployed (2026-11-22).**

Code layout:
```
backend/
  template.yaml            all AWS resources (SAM / CloudFormation)
  src/                     Lambda code (Python 3.14, no third-party deps)
    common.py              shared helpers (DynamoDB, S3, SQS, SNS, HTTP responses)
    video.py               FFmpeg helpers (probe, lossless concat, re-encode fallback)
    start_session.py  upload_url.py  end_session.py  sessions_read.py  delete_session.py  contacts.py
    on_chunk.py  sweeper.py  merge.py
  layers/ffmpeg/bin/       FFmpeg binary (downloaded, git-ignored)
  scripts/fetch_ffmpeg.sh  downloads static arm64 FFmpeg (checksum verified)
  tests/                   25 tests: real FFmpeg + mocked AWS (moto)
  requirements-dev.txt     local test deps only (boto3, moto)
```
Run the tests: `cd backend/tests && ../.venv/bin/python -m unittest test_video test_flow`

### 3.1 Template parameters
- [x] `OpsEmail`: your email for system alarms (asked at deploy time)
- [x] `IdleTimeoutSeconds` = **60** (the sweeper merges sessions idle for longer than this)
- [x] `LogRetentionDays` = **7**
- Stack name **`ecc`**, so resource names are `ecc-videos-<acct>`, `ecc-sessions`, `ecc-merge`, …

### 3.2 Amazon Cognito (User Pool only)
- [x] User Pool: sign-in with **email**, auto-verify email, password min 8 characters (upper + lower + number), no MFA, emails sent by Cognito
- [x] App Client: **no client secret**, auth flows `USER_SRP_AUTH` + `REFRESH_TOKEN_AUTH` + `USER_PASSWORD_AUTH`
  - Change: `USER_PASSWORD_AUTH` was added so test scripts can log in from the CLI. It's still HTTPS-only.
- [x] Token validity: access/ID **1 h**, refresh **30 days**
- [x] ❌ No Identity Pool (would need IAM roles, which Learner Lab blocks)

### 3.3 Amazon S3: `ecc-videos-<accountId>`
- [x] Block **all** public access
- [x] Default encryption **SSE-S3** (free; KMS would cost per request)
- [x] Versioning **off** (cost)
- [x] Event notification: `ObjectCreated` on prefix `raw/`, suffix `.mp4` → `OnChunkFunction`
- [x] Lifecycle: abort incomplete multipart uploads after 1 day
- [x] Key layout: `raw/<userId>/<sessionId>/chunk_00001.mp4` and `final/<userId>/<sessionId>/video.mp4`
- [x] No CORS (mobile app only)
- Upload URLs are signed with `Content-Type: video/mp4`, so the app must send that header on the PUT

### 3.4 Amazon DynamoDB (on-demand billing)
- [x] **Sessions** table `ecc-sessions`: PK `userId`, SK `sessionId` (time-ordered, so history sorts newest-first)
  - States: `RECORDING → MERGING → COMPLETE / PARTIAL / EMPTY`, plus `FAILED` after 3 failed merges and a short-lived `DELETING`
  - Attributes: `receivedChunks` (number set), `expectedChunks`, `startedAt`, `endedAt`, `lastChunkAt`, `location`, `finalKey`, `gaps`, `corruptChunks`, `durationSeconds`, `mergeAttempts`, `dirty`
  - **Sparse GSI `ActiveSessions`** (keys only): `activeFlag` exists only while RECORDING
- [x] **Contacts** table `ecc-contacts`: PK `userId`, SK `contactEmail`. A special `#TOPIC` item stores the user's SNS topic ARN.

### 3.5 Amazon API Gateway (HTTP API)
- [x] **JWT authorizer**: issuer = Cognito User Pool URL, audience = App Client ID
- [x] Throttling: rate **10 req/s**, burst **20**
- [x] Routes (all JWT-protected; a user can only ever reach their own data):

| Method | Route | Lambda | Body / result |
|---|---|---|---|
| POST | `/sessions` | start-session | `{location:{lat,lng,accuracy}, alert:true}` → `{sessionId}` |
| POST | `/sessions/{id}/chunks/{n}/url` | upload-url | → `{url, method:"PUT", headers, key, expiresIn}` |
| POST | `/sessions/{id}/end` | end-session | `{totalChunks}` → session summary |
| GET | `/sessions` | sessions-read | → 50 newest sessions |
| GET | `/sessions/{id}` | sessions-read | → summary + `videoUrl`; `?includeChunks=true` adds per-chunk URLs |
| DELETE | `/sessions/{id}` | delete-session | Permanently deletes chunks, video and metadata. **409** while RECORDING/MERGING |
| GET | `/contacts` | contacts | → contacts + `confirmed` flag |
| POST | `/contacts` | contacts | `{email, name}` (max 10 per user) |
| DELETE | `/contacts/{email}` | contacts | Change: delete takes the email in the path |

### 3.6 AWS Lambda (Python 3.14, arm64, `Role: LabRole`)
- [x] Every function has an explicit log group with 7-day retention
- [x] No reserved concurrency

| Function (`ecc-…`) | Trigger | Memory | Timeout | Job |
|---|---|---|---|---|
| start-session | API | 256 MB | 10 s | Create session, email the SOS alert with a map link |
| upload-url | API | 256 MB | 10 s | Presigned PUT URL (15 min) |
| end-session | API | 256 MB | 10 s | Store `expectedChunks`; queue merge if complete |
| sessions-read | API | 256 MB | 10 s | History + presigned GET links (1 h) |
| delete-session | API | 256 MB | 30 s | Mark DELETING → delete `raw/` + `final/` objects → delete record (added 2026-11-22) |
| contacts | API | 256 MB | 10 s | Per-user SNS topic + email subscriptions |
| on-chunk | S3 event | 256 MB | 10 s | Record chunk (duplicates ignored; chunks for deleted sessions are removed); queue merge if complete; reopen finished sessions on late chunks; mark `dirty` if a merge is running |
| sweeper | EventBridge | 256 MB | 30 s | Queue merges for sessions idle > 60 s |
| merge | SQS | 2048 MB, **4 GB /tmp** | 300 s | Lock → download → FFmpeg → upload `final/` → status → "video ready" email |

Merge behaviour:
- If all chunks have the same format, they're joined **without re-encoding**. If formats differ (e.g. the camera was switched), it re-encodes to 720×1280 H.264/AAC.
- Unreadable chunks are skipped and listed in `corruptChunks`. Missing numbers go in `gaps`.
- **COMPLETE** only if Stop was received and every chunk 1..N merged. Otherwise **PARTIAL**.
- On error: unlock, then retry. After 3 attempts the session becomes **FAILED**, the message goes to the DLQ, and the alarm fires.

### 3.7 Lambda Layer: FFmpeg
- [x] `scripts/fetch_ffmpeg.sh` downloads a static **arm64** build (johnvansickle.com, MD5 verified) to `layers/ffmpeg/bin/ffmpeg`, which is `/opt/bin/ffmpeg` in Lambda
- [x] SAM uploads it via S3

### 3.8 Amazon SQS
- [x] `ecc-merge`: visibility timeout **1800 s**
- [x] `ecc-merge-dlq`: `maxReceiveCount` = 3, kept 14 days
- [x] Event source mapping → merge: batch size **1**, **MaximumConcurrency = 2**

### 3.9 Amazon EventBridge
- [x] Rule `rate(1 minute)` → sweeper

### 3.10 Amazon SNS
- [x] `ecc-ops-alerts` subscribed to `OpsEmail`
- [x] Per-user topics `ecc-contacts-<userId>`, created at runtime by the contacts Lambda

### 3.11 Amazon CloudWatch
- [x] Alarm `ecc-merge-dlq-not-empty` → ops alerts
- [x] Alarm `ecc-merge-errors` → ops alerts
- [ ] Optional: dashboard for the demo (not built; decide later)

### 3.12 Stack outputs
- [x] `ApiUrl`, `UserPoolId`, `UserPoolClientId`, `BucketName`, `Region`

### 3.13 Local verification
- [x] `sam validate --lint` passes
- [x] `sam build` succeeds
- [x] 8 FFmpeg tests: lossless join, mixed formats re-encoded, corrupt chunk skipped, silent chunk handled
- [x] 17 flow tests (mocked AWS): delete (removes everything, blocked while recording, other user = 404, late chunk after delete cleaned up), normal stop, Stop before last chunks arrive, phone dies (PARTIAL), late chunk re-merge then COMPLETE, gaps, duplicate S3 events, duplicate merge jobs, chunk during merge, empty session, 3 failures then FAILED, user isolation, bad input, contacts + SOS alert, history order + chunk URLs

### Known limitations (worth mentioning in the report)
- **The backend only works while the Learner Lab session is running** (tested 2026-11-22: after *End Lab* the app stopped working). Start the lab before every demo. Clicking *Start Lab* again during a session resets the ~4 h timer. Recordings made while the lab is off stay queued on the phone and upload automatically once the lab is running again.
- Links in emails are presigned with LabRole's temporary credentials, so they stop working when those expire (a few hours). The app always fetches fresh links.
- A 60 s idle timeout can merge early on a very slow network. The late chunk triggers an automatic re-merge.
- Chunks never uploaded before a phone is destroyed are lost (at most what was still in the phone's queue).

---

## Phase 4: Deploy 🤖 + 👤

Status: **deployed 2026-11-22, stack `ecc` in us-east-1.**

- [x] 👤 Put your alarm email in `backend/deploy.env` (`OPS_EMAIL=`, git-ignored)
- [x] 🤖 `backend/scripts/deploy.sh` checks credentials → downloads FFmpeg if missing → `sam build` → `sam deploy` → writes `lib/config/aws_config.dart` (git-ignored)
  - No `--guided` needed: the script passes every setting, and SAM never tries to create IAM roles
- [x] 👤 Confirmed the **ecc-ops-alerts** subscription email
- [x] 🧪 Stack status `CREATE_COMPLETE`
- [x] 🧪 `backend/scripts/smoke_test.sh` (live, cleans up after itself) passed:
  - Request without a token → 401
  - Test user → Cognito login → start session → 2 chunks via presigned PUT → Stop
  - S3 event → SQS → FFmpeg merge in **0.9 s, 144 MB memory** → **COMPLETE, 6.02 s video**
  - Downloaded `final/video.mp4` is valid H.264
  - DELETE removes all S3 objects; the session then returns 404

Re-deploy any time (e.g. after code changes): `backend/scripts/deploy.sh`
Run the live check: `backend/scripts/smoke_test.sh`

---

## Phase 4b: Flutter app 📱

Status: **working on a real phone (2026-11-22).** First recording: 3 chunks → COMPLETE, 19.08 s video, lossless join (no re-encode), merged in 1.3 s using 205 MB.

```
lib/
  main.dart                     Amplify Auth (client library only) + Authenticator login UI
  config/aws_config.dart        GENERATED by deploy.sh (git-ignored)
  config/amplify_config.dart    Cognito User Pool config built from AwsConfig
  services/api_client.dart      HTTP API calls with the Cognito ID token
  services/upload_queue.dart    crash-safe upload queue (folder per session on the phone)
  services/chunk_recorder.dart  camera → 10 s MP4 chunks, GPS capture
  screens/home_screen.dart      SOS button + upload status
  screens/record_screen.dart    live preview, REC timer, chunk/upload counters, STOP
  screens/history_screen.dart   recordings list with status
  screens/session_detail_screen.dart  play the merged video or individual chunks; delete (with confirmation)
  screens/contacts_screen.dart  add/remove emergency contacts
```

How it handles failures:
- [x] Each chunk is saved to the phone first, and deleted only after S3 accepts it
- [x] No network → chunks stay queued; retry with backoff (2 → 32 s); resumes on app restart
- [x] SOS works offline: the backend session is created once the network is back
- [x] App sent to background → current chunk saved; recording continues in the same session on return
- [x] Back button while recording = Stop (a session is never abandoned silently)
- [x] Screen kept awake while recording
- [x] Backend forgot the session (e.g. new lab account) → a new session is created automatically

Platform setup:
- [x] Android: INTERNET, CAMERA, RECORD_AUDIO, location permissions; `minSdk 24`
- [x] iOS: camera / microphone / location usage descriptions in `Info.plist`

To run on your phone (Android, USB debugging on):
- [x] `flutter run` (or install `build/app/outputs/flutter-apk/app-debug.apk`)
- [x] Sign up in the app → enter the code from the verification email → sign in

Known limitations:
- Recording stops while the app is in the background (Android/iOS camera rules); it resumes on return
- Uploads only run while the app is open

---

## Phase 5: Verification / demo tests 🧪

- [x] Sign up in the app → verification email arrives → login works
- [ ] Add an emergency contact → contact confirms the SNS email
- [x] **Normal** (verified on phone): record ~40 s → Stop → 4 chunks in `raw/` → `final/video.mp4` → "video ready" email
- [ ] **Bad internet**: Wi-Fi off mid-recording → chunks queue on the phone → Wi-Fi on → uploads resume → merge
- [ ] **Phone dies**: force-close the app while recording → within 1–2 min the session becomes **PARTIAL** with a video
- [ ] **Late recovery**: reopen the app → leftover chunks upload → video re-merged and longer
- [x] CloudWatch: logs visible for every function, alarms in OK state, DLQ empty

---

## Phase 6: Switching to a new lab account

- [ ] Phase 1 (new credentials)
- [ ] Phase 2 (feasibility checks; at least the SAM hello-world)
- [ ] Phase 4 (`backend/scripts/deploy.sh`), then `backend/scripts/smoke_test.sh`
- [ ] Rebuild and install the Flutter app (new config)
- [ ] Re-confirm SNS emails, re-register users

---

## Phase 7: Cost / teardown

- [ ] Check the remaining budget in the Learner Lab panel regularly
- [ ] `sam delete` removes the whole stack (empty the S3 bucket first, or the delete fails)
- [ ] Nothing in this design runs continuously except the 1-minute sweeper (~43k invocations/month, inside the free tier)

---

## Open questions
- [x] Lambda Python runtime: **3.14** (Phase 2)
- [ ] Copy data between lab accounts, or start fresh each time?
- [ ] Is a CloudWatch dashboard wanted for the demo?
