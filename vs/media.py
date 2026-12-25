import subprocess
from pathlib import Path


class BadVideo(Exception):
    pass


def probe(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_type:format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    lines = result.stdout.split()
    if result.returncode or "video" not in lines:
        raise BadVideo(f"Cannot read video: {path.name}")
    try:
        return float(lines[-1])
    except ValueError:
        raise BadVideo(f"Video has no duration: {path.name}") from None


def cut_clip(video, start_s: float, end_s: float, out_dir: Path, name: str) -> Path:
    start = max(0.0, start_s - 2)
    end = min(video.duration_s, end_s + 2)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{name}.mp4"
    if not out.exists():
        part = out_dir / f"{name}.part.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-i", str(video.path), "-t", str(end - start),
             "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(part)],
            check=True,
        )
        part.rename(out)
    return out
