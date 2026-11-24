#!/usr/bin/env bash
# Live end-to-end check against the deployed stack:
# test user -> login -> start session -> 2 chunks via presigned PUT -> Stop
# -> wait for merge -> verify COMPLETE + final video -> clean up test data.
set -euo pipefail
BACKEND="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$BACKEND")"
export AWS_SHARED_CREDENTIALS_FILE="$ROOT/.aws/credentials" AWS_CONFIG_FILE="$ROOT/.aws/config"
set -a; source "$BACKEND/deploy.env"; set +a
: "${STACK_NAME:=ecc}" "${REGION:=us-east-1}"

out() { aws cloudformation describe-stacks --stack-name "$STACK_NAME" --region "$REGION" \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
PY=$(command -v python3 || command -v python)
json() { "$PY" -c "import sys, json; print(json.load(sys.stdin)$1)"; }

API=$(out ApiUrl); POOL=$(out UserPoolId); CLIENT=$(out UserPoolClientId); BUCKET=$(out BucketName)
EMAIL="smoke-$(date +%s)@example.com"; PASS="Smoke$(date +%s)Aa1"
TMP=$(mktemp -d); USER_SUB=""

cleanup() {
  echo "==> Cleaning up test data"
  if [[ -n "$USER_SUB" ]]; then
    aws s3 rm "s3://$BUCKET/raw/$USER_SUB/" --recursive --quiet || true
    aws s3 rm "s3://$BUCKET/final/$USER_SUB/" --recursive --quiet || true
    for sid in $(aws dynamodb query --table-name "$STACK_NAME-sessions" \
        --key-condition-expression "userId = :u" --expression-attribute-values "{\":u\":{\"S\":\"$USER_SUB\"}}" \
        --query 'Items[].sessionId.S' --output text); do
      aws dynamodb delete-item --table-name "$STACK_NAME-sessions" \
        --key "{\"userId\":{\"S\":\"$USER_SUB\"},\"sessionId\":{\"S\":\"$sid\"}}"
    done
  fi
  aws cognito-idp admin-delete-user --user-pool-id "$POOL" --username "$EMAIL" 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT

echo "==> 1. Unauthenticated request is rejected"
code=$(curl -s -o /dev/null -w '%{http_code}' "$API/sessions")
[[ "$code" == 401 ]] && echo "   401 OK" || { echo "   expected 401, got $code"; exit 1; }

echo "==> 2. Create test user + log in"
aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$EMAIL" --message-action SUPPRESS >/dev/null
aws cognito-idp admin-set-user-password --user-pool-id "$POOL" --username "$EMAIL" --password "$PASS" --permanent
TOKEN=$(aws cognito-idp initiate-auth --client-id "$CLIENT" --auth-flow USER_PASSWORD_AUTH \
  --auth-parameters "USERNAME=$EMAIL,PASSWORD=$PASS" --query AuthenticationResult.IdToken --output text)
USER_SUB=$(aws cognito-idp admin-get-user --user-pool-id "$POOL" --username "$EMAIL" \
  --query "UserAttributes[?Name=='sub'].Value" --output text)
AUTH=(-H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json")

echo "==> 3. Start session"
SID=$(curl -sf "${AUTH[@]}" -X POST "$API/sessions" -d '{"location":{"lat":23.02,"lng":72.57},"alert":false}' | json '["sessionId"]')
echo "   session $SID"

ENC=$(ffmpeg -hide_banner -encoders 2>/dev/null | grep -q libx264 && echo libx264 || echo libopenh264)
echo "==> 4. Upload 2 chunks (presigned PUT straight to S3)"
for n in 1 2; do
  ffmpeg -hide_banner -loglevel error -y -f lavfi -i "testsrc=size=640x360:rate=30:duration=3" \
    -f lavfi -i "sine=frequency=440:duration=3" -c:v "$ENC" -pix_fmt yuv420p -c:a aac "$TMP/c$n.mp4"
  URL=$(curl -sf "${AUTH[@]}" -X POST "$API/sessions/$SID/chunks/$n/url" | json '["url"]')
  code=$(curl -s -o /dev/null -w '%{http_code}' -X PUT -H "Content-Type: video/mp4" --data-binary "@$TMP/c$n.mp4" "$URL")
  [[ "$code" == 200 ]] && echo "   chunk $n uploaded" || { echo "   upload failed: HTTP $code"; exit 1; }
done

echo "==> 5. Stop (totalChunks=2)"
curl -sf "${AUTH[@]}" -X POST "$API/sessions/$SID/end" -d '{"totalChunks":2}' >/dev/null

echo "==> 6. Waiting for merge (S3 event -> SQS -> FFmpeg)"
for i in $(seq 1 30); do
  STATUS=$(curl -sf "${AUTH[@]}" "$API/sessions/$SID" | json '["status"]')
  [[ "$STATUS" == COMPLETE || "$STATUS" == PARTIAL || "$STATUS" == FAILED ]] && break
  sleep 4
done
RESULT=$(curl -sf "${AUTH[@]}" "$API/sessions/$SID")
echo "   status=$(echo "$RESULT" | json '["status"]') duration=$(echo "$RESULT" | json '["durationSeconds"]')s chunks=$(echo "$RESULT" | json '["receivedChunks"]')"
[[ "$STATUS" == COMPLETE ]] || { echo "   FAILED: expected COMPLETE. Check CloudWatch logs for $STACK_NAME-merge"; exit 1; }

echo "==> 7. Download merged video and check it"
curl -sf -o "$TMP/final.mp4" "$(echo "$RESULT" | json '["videoUrl"]')"
ffmpeg -hide_banner -i "$TMP/final.mp4" 2>&1 | grep -E 'Duration|Video:' | sed 's/^/   /' || true
echo "==> 8. Delete the recording"
code=$(curl -s -o /dev/null -w '%{http_code}' "${AUTH[@]}" -X DELETE "$API/sessions/$SID")
[[ "$code" == 200 ]] || { echo "   delete failed: HTTP $code"; exit 1; }
left=$( (aws s3 ls "s3://$BUCKET/raw/$USER_SUB/$SID/" --recursive || true) | wc -l)
code=$(curl -s -o /dev/null -w '%{http_code}' "${AUTH[@]}" "$API/sessions/$SID")
[[ "$left" == 0 && "$code" == 404 ]] && echo "   deleted: S3 objects gone, session 404" || { echo "   delete incomplete (objects=$left, GET=$code)"; exit 1; }
echo "SMOKE TEST PASSED"
