"""FFmpeg helpers for merging 10-second MP4 chunks into one video.

Pure functions (no AWS calls), so they can be unit tested locally with a
normal ffmpeg install.
"""

import os
import re
import subprocess

FFMPEG = os.environ.get("FFMPEG_PATH", "/opt/bin/ffmpeg")
H264_ENCODER = os.environ.get("FFMPEG_H264_ENCODER", "libx264")

CHUNK_KEY_RE = re.compile(r"^raw/([^/]+)/([^/]+)/chunk_(\d{5})\.mp4$")

_DURATION_RE = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
_VIDEO_RE = re.compile(r"Stream #\S+.*?: Video: (\w+).*?, (\d{2,5})x(\d{2,5})")
_AUDIO_RE = re.compile(r"Stream #\S+.*?: Audio: (\w+).*?, (\d+) Hz, ([\w.]+)")
_ROTATION_RE = re.compile(r"rotation of (-?[\d.]+) degrees")


def chunk_key(user_id: str, session_id: str, n: int) -> str:
    return f"raw/{user_id}/{session_id}/chunk_{n:05d}.mp4"


def final_key(user_id: str, session_id: str) -> str:
    return f"final/{user_id}/{session_id}/video.mp4"


def parse_chunk_key(key: str):
    """Return (user_id, session_id, n) or None if the key is not a chunk."""
    m = CHUNK_KEY_RE.match(key)
    if not m:
        return None
    return m.group(1), m.group(2), int(m.group(3))


def compute_gaps(present, expected=None):
    """Chunk numbers missing between 1 and max(expected, highest present)."""
    present = set(present)
    upper = max([expected or 0, *present]) if present else (expected or 0)
    return [n for n in range(1, upper + 1) if n not in present]


def is_complete(received, expected) -> bool:
    if not expected:
        return False
    received = set(int(n) for n in (received or ()))
    return all(n in received for n in range(1, int(expected) + 1))


def parse_probe(stderr: str):
    """Extract stream info from `ffmpeg -i file` output.

    Returns None if the file has no video stream (corrupt or not a video).
    """
    v = _VIDEO_RE.search(stderr)
    if not v:
        return None
    a = _AUDIO_RE.search(stderr)
    d = _DURATION_RE.search(stderr)
    r = _ROTATION_RE.search(stderr)
    duration = 0.0
    if d:
        h, m, s = d.groups()
        duration = int(h) * 3600 + int(m) * 60 + float(s)
    return {
        "vcodec": v.group(1),
        "width": int(v.group(2)),
        "height": int(v.group(3)),
        "rotation": float(r.group(1)) if r else 0.0,
        "acodec": a.group(1) if a else None,
        "arate": int(a.group(2)) if a else None,
        "alayout": a.group(3) if a else None,
        "duration": duration,
    }


def signature(info) -> tuple:
    """Chunks can be joined without re-encoding only if these all match."""
    return (info["vcodec"], info["width"], info["height"], info["rotation"],
            info["acodec"], info["arate"], info["alayout"])


def probe(path: str):
    # `ffmpeg -i` with no output exits non-zero but prints stream info.
    proc = subprocess.run([FFMPEG, "-hide_banner", "-i", path],
                          capture_output=True, text=True, timeout=30)
    return parse_probe(proc.stderr)


def _run(args, timeout):
    proc = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args],
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr[-500:]}")


def concat_copy(paths, out_path, workdir, timeout=240):
    """Join same-format chunks losslessly (fast, no re-encode)."""
    list_path = os.path.join(workdir, "concat.txt")
    with open(list_path, "w") as f:
        for p in paths:
            f.write(f"file '{p}'\n")
    _run(["-f", "concat", "-safe", "0", "-i", list_path,
          "-c", "copy", "-movflags", "+faststart", out_path], timeout)


def normalize(path, out_path, has_audio, timeout=120):
    """Re-encode one chunk to a common format (720x1280 portrait canvas,
    30 fps, H.264 + AAC) so chunks with different settings can be joined.
    """
    vf = ("scale=720:1280:force_original_aspect_ratio=decrease,"
          "pad=720:1280:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30")
    args = ["-i", path]
    if not has_audio:
        args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-shortest"]
    args += ["-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
             "-vf", vf, "-c:v", H264_ENCODER, "-pix_fmt", "yuv420p"]
    if H264_ENCODER == "libx264":
        args += ["-preset", "veryfast", "-crf", "26"]
    args += ["-c:a", "aac", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", out_path]
    _run(args, timeout)


def merge_chunks(chunk_paths, out_path, workdir):
    """Merge ordered chunk files into out_path.

    Returns dict(merged=[indexes used], corrupt=[indexes skipped],
    duration=seconds, reencoded=bool). Raises if nothing usable.
    """
    infos = [probe(p) for p in chunk_paths]
    usable = [i for i, info in enumerate(infos) if info]
    corrupt = [i for i, info in enumerate(infos) if not info]
    if not usable:
        raise RuntimeError("no playable chunks")

    sigs = {signature(infos[i]) for i in usable}
    reencoded = len(sigs) > 1
    if not reencoded:
        try:
            concat_copy([chunk_paths[i] for i in usable], out_path, workdir)
        except RuntimeError:
            reencoded = True

    if reencoded:
        normalized, kept = [], []
        for i in usable:
            npath = os.path.join(workdir, f"norm_{i:05d}.mp4")
            try:
                normalize(chunk_paths[i], npath, has_audio=bool(infos[i]["acodec"]))
                normalized.append(npath)
                kept.append(i)
            except (RuntimeError, subprocess.TimeoutExpired):
                corrupt.append(i)
        if not normalized:
            raise RuntimeError("no chunks survived re-encoding")
        concat_copy(normalized, out_path, workdir)
        usable = kept

    return {
        "merged": usable,
        "corrupt": sorted(corrupt),
        "duration": round(sum(infos[i]["duration"] for i in usable), 2),
        "reencoded": reencoded,
    }
