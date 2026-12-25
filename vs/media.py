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
