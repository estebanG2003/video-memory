"""Instagram / Facebook: logged-out audio download, then faster-whisper on the GPU or CPU."""
import functools
import importlib.util
import os
import re
from pathlib import Path

BLOCKED_RE = re.compile(r"http error (401|403|429)|log ?in|sign in|rate.?limit|checkpoint|empty media response", re.I)


class Blocked(RuntimeError):
    """The site refused a logged-out download. Never retry with a login."""


def is_blocked(message: str) -> bool:
    """True when yt-dlp's error means the site refused a logged-out request."""
    return bool(BLOCKED_RE.search(message))


def download(url: str, workdir: str) -> tuple[Path, dict]:
    import yt_dlp

    opts = {"format": "ba/b", "outtmpl": str(Path(workdir) / "%(id)s.%(ext)s"),
            "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "cachedir": False}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return Path(ydl.prepare_filename(info)), info
    except yt_dlp.utils.DownloadError as e:
        if is_blocked(str(e)):
            raise Blocked("the site refused a logged-out download (the video may be private, or the site is limiting downloads for now)") from e
        raise


def _add_cuda_dll_dirs() -> None:
    """pip's nvidia-cublas/cudnn put DLLs in a package folder, not on PATH; CTranslate2 needs them findable.

    Located through the import system, not site.getsitepackages(): uv's `--with` packages live in a
    separate layer that site.getsitepackages() doesn't list.
    """
    if not hasattr(os, "add_dll_directory"):
        return
    for lib in ("cublas", "cudnn"):
        try:
            spec = importlib.util.find_spec(f"nvidia.{lib}")
        except ModuleNotFoundError:
            continue
        for loc in (spec.submodule_search_locations or []) if spec else []:
            d = Path(loc) / "bin"
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = f"{d}{os.pathsep}{os.environ['PATH']}"


@functools.cache  # one model per process; also avoids a hang seen once when two CUDA models loaded in one process
def _load(want_gpu: bool):
    _add_cuda_dll_dirs()
    import numpy as np
    from faster_whisper import WhisperModel

    tries = ([("cuda", "float16")] if want_gpu else []) + [("cpu", "int8")]
    for device, compute_type in tries:
        try:
            model = WhisperModel("small", device=device, compute_type=compute_type)
            # missing CUDA DLLs only fail on the first decode, so prove the device here
            list(model.transcribe(np.zeros(16000, dtype=np.float32))[0])
            return model, device
        except Exception:  # any CUDA failure falls back to the CPU; a CPU failure is real
            if device == "cpu":
                raise


def transcribe(path: Path, want_gpu: bool) -> tuple[str, str, str]:
    model, device = _load(want_gpu)
    segs, info = model.transcribe(str(path), vad_filter=True)
    return " ".join(s.text.strip() for s in segs).strip(), info.language, device
