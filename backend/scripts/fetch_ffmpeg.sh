#!/usr/bin/env bash
# Downloads a static arm64 FFmpeg build into layers/ffmpeg/bin/ffmpeg
# (the Lambda layer exposes it at /opt/bin/ffmpeg). Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/.."

DEST=layers/ffmpeg/bin/ffmpeg
NAME=ffmpeg-release-arm64-static.tar.xz
URL=https://johnvansickle.com/ffmpeg/releases/$NAME

if [[ -x "$DEST" ]]; then
  echo "FFmpeg already present: $DEST"
  exit 0
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
echo "Downloading $URL ..."
curl -fL --retry 3 -o "$TMP/$NAME" "$URL"
curl -fsL --retry 3 -o "$TMP/$NAME.md5" "$URL.md5"
(cd "$TMP" && md5sum -c "$NAME.md5")

tar -xJf "$TMP/$NAME" -C "$TMP" --wildcards '*/ffmpeg'
install -m 755 "$TMP"/ffmpeg-*-arm64-static/ffmpeg "$DEST"
file "$DEST" | grep -q 'ARM aarch64' || { echo "Unexpected binary type"; exit 1; }
echo "Installed $DEST ($(du -h "$DEST" | cut -f1))"
