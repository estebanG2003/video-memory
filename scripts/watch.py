# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "playwright>=1.48",
#   "yt-dlp>=2026.10.26",
#   "youtube-transcript-api>=1.2",
# ]
# ///
"""Watch YouTube playlists: every video added to one gets its transcript saved, with no one asking.

Usage: uv run --quiet --script watch.py add <playlist link>
       uv run --quiet --script watch.py remove <playlist link | all>
       uv run --quiet --script watch.py status
       uv run --quiet --script watch.py --sweep          (what the scheduled task runs)
Last line of output: WATCHING / STOPPED / STATUS / NOT_SET_UP / FAILED.

YouTube sends nothing when a video is added to a playlist, so a Windows scheduled task checks every 30 minutes and
at logon. The playlist must be Unlisted or Public: Private ones and Watch Later need a login, which this never uses.
"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

import channel
import transcribe
import vm_config

TASK = "video-memory-watch"
EVERY = "PT30M"
MAX_FAILS = 3  # a video that fails this many sweeps (private, deleted, no transcript) is left alone
HOME = vm_config.CONFIG_PATH.parent
STATE_PATH, LOG_PATH, LAUNCHER = HOME / "watch-state.json", HOME / "watch.log", HOME / "watch_launch.py"
_LIST = re.compile(r"[?&]list=([A-Za-z0-9_-]+)")
PRIVATE_LISTS = {"WL": "Watch Later", "LL": "Liked videos"}


def playlist_id(link: str) -> str:
    link = (link or "").strip()
    m = _LIST.search(link)
    if not (m and re.match(r"https?://([a-z0-9-]+\.)?youtube\.com/", link, re.I)):
        raise ValueError("not a YouTube playlist link")
    pid = m.group(1)
    if pid in PRIVATE_LISTS:
        raise ValueError(f"{PRIVATE_LISTS[pid]} is private to your account, so it can't be watched without logging in."
                         " Make a playlist, set it to Unlisted, and save videos there instead")
    return pid


def playlist_url(pid: str) -> str:
    return f"https://www.youtube.com/playlist?list={pid}"


def pick_new(entries: list[dict], folder: Path, fails: dict) -> list[dict]:
    """Not saved anywhere in the folder (re-cuts included) and not given up on."""
    return [e for e in entries if not vm_config.saved_youtube(folder, e["id"]) and fails.get(e["id"], 0) < MAX_FAILS]


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"last_check": None, "fails": {}}


def write_state(state: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    channel.write_json(STATE_PATH, state)


def log(line: str) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} {line.rstrip()}\n")


def save_one(url: str) -> tuple[int, str]:
    """transcribe.main in-process -> (exit code, its last line)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = transcribe.main([url])
    return code, (buf.getvalue().strip().splitlines() or [""])[-1]


def sweep(cfg: dict, lister=channel.list_videos, save=save_one, log=log) -> int:
    """One pass over every watched playlist. 0 done, 3 blocked (the next run retries)."""
    folder = vm_config.folder(cfg) / "transcripts"
    state = load_state()
    fails = state.setdefault("fails", {})
    try:
        for pl in cfg.get("watch", []):
            try:
                _, entries = lister(playlist_url(pl["id"]), name=("title",))
            except Exception as e:
                log(f"{pl.get('title') or pl['id']}: could not read the playlist ({_first_line(e)})")
                continue
            for e in pick_new(entries, folder, fails):
                code, last = save(f"https://www.youtube.com/watch?v={e['id']}")
                if code == 0:
                    fails.pop(e["id"], None)
                    log(f"saved {e['id']} {e.get('title') or ''} -> {last}")
                elif code == 3:
                    log(f"YouTube is rate-limiting, trying again next run: {last}")
                    return 3
                else:
                    fails[e["id"]] = fails.get(e["id"], 0) + 1
                    log(f"failed {e['id']} ({fails[e['id']]}/{MAX_FAILS}) {e.get('title') or ''}: {last}")
        return 0
    finally:
        state["last_check"] = datetime.now().isoformat(timespec="minutes")
        write_state(state)


def _first_line(e: Exception) -> str:
    return str(e).splitlines()[0] if str(e) else type(e).__name__


# --- scheduled task -----------------------------------------------------------

def uvw_exe() -> str:
    """uvw is uv without a console window; falls back to uv (a window flashes) if it's missing."""
    uv = Path(vm_config.uv_exe())
    return str(uv.with_name("uvw.exe")) if uv.with_name("uvw.exe").exists() else str(uv)


def task_xml(uvw: str, launcher: Path, user: str, start: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>video-memory: save transcripts of videos added to watched YouTube playlists</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><UserId>{escape(user)}</UserId></LogonTrigger>
    <TimeTrigger><StartBoundary>{start}</StartBoundary><Enabled>true</Enabled>
      <Repetition><Interval>{EVERY}</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition></TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(uvw)}</Command><Arguments>run --quiet --script "{escape(str(launcher))}"</Arguments></Exec></Actions>
</Task>
"""


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def register_task(cfg: dict) -> None:
    """Copy the launcher to a fixed place (the plugin folder moves on every update) and (re)create the task."""
    shutil.copyfile(Path(__file__).with_name("watch_launch.py"), LAUNCHER)
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".lstrip("\\")
    xml = HOME / "watch-task.xml"
    xml.write_text(task_xml(cfg["uvw"], LAUNCHER, user, datetime.now().strftime("%Y-%m-%dT%H:%M:00")),
                   encoding="utf-16")
    r = _schtasks("/create", "/tn", TASK, "/xml", str(xml), "/f")
    if r.returncode:
        raise RuntimeError(f"could not create the scheduled task: {(r.stderr or r.stdout).strip()}")


def task_exists() -> bool:
    return _schtasks("/query", "/tn", TASK).returncode == 0


# --- commands -----------------------------------------------------------------

def cmd_add(cfg: dict, link: str, lister=channel.list_videos) -> int:
    try:
        pid = playlist_id(link)
    except ValueError as e:
        print(f"FAILED: {e}")
        return 1
    try:
        title, entries = lister(playlist_url(pid), name=("title",))
    except Exception as e:
        print(f"FAILED: couldn't open that playlist ({_first_line(e)}). Set it to Unlisted or Public in YouTube"
              " (playlist > ... > Privacy) and try again")
        return 1
    watch = [p for p in cfg.get("watch", []) if p["id"] != pid] + [{"id": pid, "title": title}]
    cfg |= {"watch": watch, "watch_script": str(Path(__file__).resolve()), "uvw": uvw_exe()}
    vm_config.save(cfg)
    register_task(cfg)
    _schtasks("/run", "/tn", TASK)  # first sweep now: saves what's already in the playlist
    left = len(pick_new(entries, vm_config.folder(cfg) / "transcripts", load_state().get("fails", {})))
    print(f"WATCHING: {title} · {len(entries)} videos, {left} not saved yet · checked every 30 minutes and at logon")
    return 0


def cmd_remove(cfg: dict, link: str) -> int:
    if link.strip().lower() == "all":
        gone, keep = cfg.get("watch", []), []
    else:
        try:
            pid = playlist_id(link)
        except ValueError as e:
            print(f"FAILED: {e}")
            return 1
        gone = [p for p in cfg.get("watch", []) if p["id"] == pid]
        keep = [p for p in cfg.get("watch", []) if p["id"] != pid]
    if not gone:
        print("FAILED: that playlist isn't being watched")
        return 1
    cfg["watch"] = keep
    vm_config.save(cfg)
    if not keep:
        _schtasks("/delete", "/tn", TASK, "/f")
    names = ", ".join(p["title"] for p in gone)
    print(f"STOPPED: {names}" + ("" if keep else " · nothing is watched now, the scheduled task is removed"))
    return 0


def cmd_status(cfg: dict) -> int:
    watch = cfg.get("watch", [])
    if not watch:
        print("STATUS: no playlist is being watched")
        return 0
    for p in watch:
        print(f"- {p['title']}: {playlist_url(p['id'])}")
    try:
        print("Recent activity:\n" + "".join(LOG_PATH.read_text(encoding="utf-8").splitlines(True)[-5:]).rstrip())
    except FileNotFoundError:
        print("Recent activity: none yet")
    task = "on" if task_exists() else "MISSING (run add again to recreate it)"
    print(f"STATUS: {len(watch)} watched · last check {load_state().get('last_check') or 'never'} · scheduled task {task}")
    return 0


def main(argv: list[str]) -> int:
    cfg = vm_config.load()
    if argv == ["--sweep"]:
        if not cfg:
            log("not set up: run the video-memory setup skill")
            return 2
        try:
            return sweep(cfg)
        except Exception:
            log("sweep crashed:\n" + traceback.format_exc())
            return 1
    if not cfg:
        print("NOT_SET_UP: run the video-memory setup skill first")
        return 2
    if len(argv) == 2 and argv[0] == "add":
        return cmd_add(cfg, argv[1])
    if len(argv) == 2 and argv[0] == "remove":
        return cmd_remove(cfg, argv[1])
    if argv == ["status"]:
        return cmd_status(cfg)
    print(__doc__)
    print("FAILED: bad arguments")
    return 1


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
