import os
import subprocess
import sys

SRC = os.path.join(os.path.dirname(__file__), "..", "src")
sys.path.insert(0, os.path.abspath(SRC))



def _pick_h264_encoder():
    """libx264 on most systems (Ubuntu/WSL); Fedora's ffmpeg only has OpenH264."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    return "libx264" if "libx264" in out else "libopenh264"


os.environ.setdefault("FFMPEG_PATH", "ffmpeg")
os.environ.setdefault("FFMPEG_H264_ENCODER", _pick_h264_encoder())


def make_chunk(path, size="640x360", seconds=2, audio=True):
    """Create a small test MP4 like a phone chunk would be."""
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=size={size}:rate=30:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    args += ["-c:v", os.environ["FFMPEG_H264_ENCODER"], "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac"]
    args.append(path)
    subprocess.run(args, check=True)
    return path
