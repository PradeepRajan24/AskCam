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


def cut_clip(video, start_s: float, end_s: float, out_dir: Path, name: str, box: tuple | None = None) -> Path:
    start = max(0.0, start_s - 2)
    end = min(video.duration_s, end_s + 2)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{name}.mp4"
    if not out.exists():
        part = out_dir / f"{name}.part.mp4"
        draw = []
        if box:  # percent of the frame
            x, y, w, h = (v / 100 for v in box)
            draw = ["-vf", f"drawbox=x=iw*{x:.4f}:y=ih*{y:.4f}:w=iw*{w:.4f}:h=ih*{h:.4f}:color=yellow:t=4"]
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-i", str(video.path), "-t", str(end - start),
             "-an", *draw, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(part)],
            check=True,
        )
        part.rename(out)
    return out


def split(path: Path, seconds: int, folder: Path) -> list[tuple[float, Path]]:
    """Cut at keyframes without re-encoding; returns (start offset, piece)."""
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "segment",
         "-segment_time", str(seconds), "-reset_timestamps", "1", str(folder / "%05d.mkv")],
        check=True,
    )
    pieces, offset = [], 0.0
    for piece in sorted(folder.glob("*.mkv")):
        pieces.append((offset, piece))
        # the first piece can carry the encoder's start delay, which is not footage
        offset += probe(piece) - _start_time(piece)
    return pieces


def _start_time(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=start_time", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout.strip() or 0)
