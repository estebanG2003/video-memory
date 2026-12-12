# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "playwright>=1.48",
#   "yt-dlp>=2026.10.26",
#   "faster-whisper>=1.2",
#   "av<19",  # av 19 dropped open(metadata_errors=) that faster-whisper 1.2.1 passes
#   "youtube-transcript-api>=1.2",
# ]
# ///
"""Save one video's transcript.

Usage: uv run --quiet --script transcribe.py <link>
Last line of output: SAVED/EXISTS <path>, or NOT_SET_UP / BLOCKED / UNSUPPORTED / FAILED.
Exit: 0 saved or exists, 1 failed or unsupported, 2 not set up, 3 blocked.
"""
import os
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import audio
import vm_config
import youtube

PROTOCOL = ("SAVED:", "EXISTS:", "NOT_SET_UP", "BLOCKED:", "UNSUPPORTED:", "FAILED:")
GPU_PKGS = ["nvidia-cublas-cu12>=12,<13", "nvidia-cudnn-cu12>=9,<10"]
HEADER = ("url", "platform", "title", "channel", "date_saved", "method", "language", "words")


def render(meta: dict, text: str) -> str:
    meta = {**meta, "words": str(len(text.split()))}  # "0" for no speech, and truthy
    head = "\n".join(f"{k}: {' '.join(str(meta.get(k) or 'unknown').split())}" for k in HEADER)
    return f"{head}\n\n{text or 'no speech detected'}\n"


def download_with_retry(url: str, workdir: str, sleep=time.sleep):
    try:
        return audio.download(url, workdir)
    except audio.Blocked:
        sleep(90)
        return audio.download(url, workdir)


def _save(out: Path, meta: dict, text: str) -> None:
    tmp = out.with_suffix(".tmp")
    tmp.write_text(render(meta, text), encoding="utf-8", newline="\n")
    tmp.replace(out)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 1
    url = argv[0]
    cfg = vm_config.load()
    if not cfg:
        print("NOT_SET_UP: run the video-memory setup skill first")
        return 2
    try:
        platform = vm_config.platform_of(url)
    except ValueError as e:
        print(f"UNSUPPORTED: {e}. Supported: YouTube, YouTube Shorts, Instagram, Facebook")
        return 1

    want_gpu = bool(cfg.get("gpu"))
    if want_gpu and platform != "youtube" and os.environ.get("VM_GPU_ENV") != "1":
        # GPU libraries are ~1 GB, so they're only pulled in on machines that have an NVIDIA card
        cmd = [vm_config.uv_exe(), "run", "--quiet", *[a for p in GPU_PKGS for a in ("--with", p)],
               "--script", str(Path(__file__).resolve()), url]
        try:
            r = subprocess.run(cmd, env={**os.environ, "VM_GPU_ENV": "1"}, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"FAILED: could not start uv ({e})")
            return 1
        print(r.stdout, end="")
        last = (r.stdout.strip().splitlines() or [""])[-1]
        if last.startswith(PROTOCOL):
            return r.returncode
        print("GPU libraries unavailable, using the processor", file=sys.stderr)
        want_gpu = False  # the CUDA environment failed: carry on here, on the processor

    folder = vm_config.folder(cfg) / "transcripts"
    meta = {"url": url, "platform": platform, "date_saved": date.today().isoformat()}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if platform == "youtube":
            vid = vm_config.youtube_id(url)
            out = folder / f"youtube-{vid}.txt"
            have = vm_config.saved_youtube(folder, vid)
            if have and have.parent.name == "recuts":
                have = have.replace(out)  # asked for by name: back into the folder that ask searches
            if have:
                print(f"EXISTS: {have}")
                return 0
            text, method = youtube.fetch(vid)
            title, channel = youtube.oembed(vid)
            meta |= {"title": title, "channel": channel, "method": method}
        else:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                path, info = download_with_retry(url, tmp)
                out = folder / f"{platform}-{info['id']}.txt"
                if out.exists():
                    print(f"EXISTS: {out}")
                    return 0
                text, language, device = audio.transcribe(path, want_gpu=want_gpu)
            caption = (info.get("description") or "").strip().split("\n")[0]
            meta |= {"title": info.get("title") or caption, "channel": info.get("uploader") or info.get("channel"),
                     "method": f"whisper-{device}", "language": language}
    except (youtube.Blocked, audio.Blocked) as e:
        print(f"BLOCKED: {e}")
        return 3
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")
        return 1
    try:
        _save(out, meta, text)
    except OSError as e:
        print(f"FAILED: could not write {out} ({e})")
        return 1
    print(f"SAVED: {out}")
    return 0


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console is cp1252
    sys.exit(main(sys.argv[1:]))
