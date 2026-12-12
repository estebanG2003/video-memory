# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Set up video-memory: save the folder, detect an NVIDIA GPU, install the browser,
then prove one YouTube video and one reel end to end (in a temp folder, so the user's folder stays clean).

Usage: uv run --quiet --script setup_check.py --folder "<path>"
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import vm_config

YOUTUBE = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
REELS = ["https://www.instagram.com/reel/DfVRSAYoFPf/",
         "https://www.facebook.com/reel/2609455262867474"]
HERE = Path(__file__).resolve().parent


def has_nvidia() -> bool:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return False
    try:
        r = subprocess.run([smi, "-L"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False  # a broken driver means no usable GPU, not a failed setup
    return r.returncode == 0 and "GPU" in r.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", required=True)
    folder = Path(ap.parse_args().folder).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    gpu = has_nvidia()
    vm_config.save({**(vm_config.load() or {}), "folder": str(folder), "gpu": gpu})  # keeps watched playlists
    print(f"folder: {folder}\ngpu: {'NVIDIA found' if gpu else 'none, using the processor'}", flush=True)

    uv = vm_config.uv_exe()
    print("installing the headless browser (about 124 MB, once)...", flush=True)
    if subprocess.run([uv, "run", "--quiet", "--no-project", "--with", "playwright",
                       "playwright", "install", "chromium"]).returncode:
        print("SETUP FAILED: browser install did not finish")
        return 1

    print("testing one YouTube video and one reel (first run also downloads the speech model, ~500 MB)...", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        def check(link: str) -> tuple[str, str | None]:
            """Returns (last output line, method line when a non-empty transcript was saved)."""
            r = subprocess.run([uv, "run", "--quiet", "--script", str(HERE / "transcribe.py"), link],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env={**os.environ, "VM_FOLDER": tmp})
            last = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            if not last.startswith("SAVED: "):
                err = (r.stderr.strip().splitlines() or [""])[-1]
                return last + (f" | {err}" if err and last == "(no output)" else ""), None
            text = Path(last[len("SAVED: "):]).read_text(encoding="utf-8")
            method = next(l for l in text.splitlines() if l.startswith("method: "))
            body = text.split("\n\n", 1)[1].strip()
            if not body or body == "no speech detected":
                return "saved an empty transcript", None
            return last, method

        last, method = check(YOUTUBE)
        if not method:
            print(f"SETUP FAILED: {YOUTUBE} -> {last}")
            return 1
        print(f"ok  {YOUTUBE}  ({method})", flush=True)
        for link in REELS:  # a deleted or refused reel must not fail setup if another proves speech-to-text
            last, method = check(link)
            if method:
                print(f"ok  {link}  ({method})", flush=True)
                break
            if last.startswith("BLOCKED:"):
                print(f"ok  {link}  (Instagram refused a logged-out download right now; "
                      "YouTube and speech-to-text still need to pass)", flush=True)
                continue
            print(f"SETUP FAILED: {link} -> {last}")
            return 1
        else:
            print("SETUP FAILED: no reel produced a transcript, so speech-to-text is untested")
            return 1
    print(f"SETUP OK: transcripts and notes will be saved in {folder}")
    return 0


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except Exception as e:  # the user is not technical: end on a readable line, never a traceback
        print(f"SETUP FAILED: {type(e).__name__}: {(str(e).splitlines() or [''])[0]}")
        sys.exit(1)
