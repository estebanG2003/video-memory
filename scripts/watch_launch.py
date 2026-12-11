# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""What the video-memory-watch scheduled task runs. Copied to ~/.video-memory/ because the plugin's own folder
changes on every update; it finds the current watch.py and runs one sweep with no window. Stdlib only."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HOME = Path.home() / ".video-memory"
INSTALLED = Path.home() / ".claude" / "plugins" / "installed_plugins.json"


def find_watch(config: dict, installed: Path = INSTALLED) -> Path | None:
    """The installed plugin's watch.py (follows updates), else the one recorded when the playlist was added."""
    try:
        plugins = json.loads(installed.read_text(encoding="utf-8")).get("plugins", {})
        for key, installs in plugins.items():
            if key.startswith("video-memory@"):
                for inst in installs:
                    p = Path(inst.get("installPath", "")) / "scripts" / "watch.py"
                    if p.exists():
                        return p
    except (OSError, ValueError, AttributeError):
        pass
    p = Path(config.get("watch_script") or "")
    return p if p.name == "watch.py" and p.exists() else None


def main() -> int:
    try:
        cfg = json.loads((HOME / "config.json").read_text(encoding="utf-8"))
        script = find_watch(cfg)
        if not script:
            raise RuntimeError("watch.py not found: is the video-memory plugin still installed?")
        return subprocess.run([cfg["uvw"], "run", "--quiet", "--script", str(script), "--sweep"],
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
    except Exception as e:
        with open(HOME / "watch.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M} launcher failed: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
