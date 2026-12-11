"""Config and link helpers shared by the video-memory scripts. Stdlib only."""
import json
import os
import re
import shutil
from pathlib import Path

CONFIG_PATH = Path.home() / ".video-memory" / "config.json"

_YT_ID = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")
_HOSTS = {
    "youtube": ("youtube.com", "youtu.be"),
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch"),
}


def load(path: Path | None = None) -> dict | None:
    try:
        return json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def save(cfg: dict, path: Path | None = None) -> None:
    path = Path(path or CONFIG_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(path)  # atomic: a crash mid-write can't leave half a config


def folder(cfg: dict) -> Path:
    return Path(os.environ.get("VM_FOLDER") or cfg["folder"])


def platform_of(url: str) -> str:
    host = re.sub(r"^https?://", "", url.strip(), flags=re.I).split("/")[0].lower()
    for platform, domains in _HOSTS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return platform
    raise ValueError(f"unsupported link: {url}")


def youtube_id(url: str) -> str:
    m = _YT_ID.search(url)
    if not m:
        raise ValueError(f"no YouTube video id in: {url}")
    return m.group(1)


def saved_youtube(folder: Path, vid: str) -> Path | None:
    """The saved transcript of a YouTube video, if any: ours, a bare <id>.txt from another transcript tool sharing
    the folder, or one a channel run set aside as a re-upload (recuts/)."""
    for p in (folder / f"youtube-{vid}.txt", folder / f"{vid}.txt", folder / "recuts" / f"youtube-{vid}.txt"):
        if p.exists():
            return p
    return None


def uv_exe() -> str:
    """uv's own installer puts it in ~/.local/bin, which a running shell may not have on PATH yet."""
    return shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv.exe")
