# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "playwright>=1.48",
#   "yt-dlp>=2026.10.26",
# ]
# ///
"""Save the transcripts of a YouTube creator's videos, back to a date or a count.

Usage: uv run --quiet --script channel.py <channel link or @handle> (--since YYYY-MM-DD | --count N)
Last line of output: STARTED / RESUMED / NOTHING_TO_DO / ALREADY_RUNNING, or NOT_SET_UP / FAILED.
The download itself runs detached, in a small window, so this command returns right away.
Exit: 0 started or nothing to do, 1 failed, 2 not set up.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from datetime import date, datetime
from pathlib import Path

import transcribe
import vm_config
import youtube

# Fetch time alone, gap excluded. Calibrated 2026-12-08 on a 60-video run: 14.46 s between saves inside a
# batch with a 10 s gap; predicted 1730 s vs 1731 s actual. Assumes no rate-limit pauses.
SECONDS_PER_VIDEO = 4.5
FAST_GAP = 3  # --fast: seconds between videos until the first warning; untested against YouTube's limit
_CHANNEL = re.compile(
    r"^(?:https?://(?:www\.|m\.)?youtube\.com/)?"
    r"(@[A-Za-z0-9._-]{3,30}|channel/UC[A-Za-z0-9_-]{22}|c/[A-Za-z0-9._-]+|user/[A-Za-z0-9._-]+)"
    r"(?:[/?#].*)?$")


# --- listing ------------------------------------------------------------------

def parse_channel(arg: str) -> tuple[str, str]:
    """-> (Videos-tab URL, key for file names)."""
    arg = (arg or "").strip()
    m = _CHANNEL.match(arg)
    if not m or ("://" not in arg and not arg.startswith("@")):
        raise ValueError(f"not a YouTube channel link: {arg}")
    path = m.group(1)
    return f"https://www.youtube.com/{path}/videos", path.lstrip("@").split("/")[-1]


def list_videos(tab_url: str) -> tuple[str, list[dict]]:
    """-> (channel name, [{id, title}] newest first). Uses the listing endpoint, not the watch pages."""
    import yt_dlp
    opts = {"extract_flat": "in_playlist", "quiet": True, "no_warnings": True, "cachedir": False}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(tab_url, download=False)
    entries = [{"id": e["id"], "title": e.get("title") or ""} for e in info.get("entries") or []
               if e and re.fullmatch(r"[A-Za-z0-9_-]{11}", e.get("id") or "")]
    return info.get("channel") or info.get("uploader") or info.get("title") or "unknown", entries


def upload_date(vid: str) -> date:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "cachedir": False}
    with yt_dlp.YoutubeDL(opts) as ydl:
        d = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)["upload_date"]
    return date(int(d[:4]), int(d[4:6]), int(d[6:]))


def cut_since(entries: list, since: date, date_of) -> list:
    """Entries uploaded on or after `since`. The list is newest first, so binary search: ~8 lookups for 300."""
    lo, hi = 0, len(entries)
    while lo < hi:
        mid = (lo + hi) // 2
        if date_of(entries[mid]) >= since:
            lo = mid + 1
        else:
            hi = mid
    return entries[:lo]


# --- progress file ------------------------------------------------------------

def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic: a crash mid-write keeps the previous progress


def on_disk(folder: Path, vid: str) -> bool:
    return (folder / f"youtube-{vid}.txt").exists() or (folder / f"{vid}.txt").exists()


def todo(state: dict, folder: Path) -> list[dict]:
    """Videos still to fetch. Ones already on disk (from any run or the single-video skill) count as saved."""
    results, left = state["results"], []
    for v in state["videos"]:
        if on_disk(folder, v["id"]):
            results[v["id"]] = "saved"
        elif results.get(v["id"]) not in ("saved", "no_transcript"):
            left.append(v)  # "failed" gets one more try per run
    return left


# --- download loop ------------------------------------------------------------

class Worker:
    def __init__(self, state_path, state, folder, open_session, methods,
                 batch=15, gap=10, rest=300, probe=300, log=None, fast=False):
        self.state_path, self.state, self.folder = Path(state_path), state, Path(folder)
        self.open_session, self.methods = open_session, methods
        self.batch, self.gap, self.rest, self.probe = batch, gap, rest, probe
        # fast: short gaps and no rests until YouTube's first warning, then the safe pacing for good
        self.fast, self._safe = fast, (gap, rest)
        if fast:
            self.gap, self.rest = min(gap, FAST_GAP), 0
        self.log = log or (lambda line: None)
        self.on_status = lambda s: None
        self.stop_ev, self.pause_ev = threading.Event(), threading.Event()
        self.queue, self.i = todo(state, folder), 0
        self.last, self.retry_at, self._times = "", 0.0, []
        self._status = "Starting"

    @property
    def status(self):
        return self._status

    @status.setter
    def status(self, s):
        self._status = s
        self.on_status(s)

    def counts(self) -> dict:
        res = [self.state["results"].get(v["id"]) for v in self.state["videos"]]
        total = len(res)
        return {"done": total - (len(self.queue) - self.i), "total": total, "saved": res.count("saved"),
                "no_transcript": res.count("no_transcript"), "failed": res.count("failed")}

    def eta_seconds(self) -> int:
        left = len(self.queue) - self.i
        fetch = sum(self._times) / len(self._times) if len(self._times) >= 3 else SECONDS_PER_VIDEO
        batches = -(-left // self.batch)  # the last video of a batch goes straight into the rest, no gap
        return int(left * fetch + (left - batches) * self.gap + max(batches - 1, 0) * self.rest)

    def _hold(self):
        if self.pause_ev.is_set():
            before, self.status = self.status, "Paused by you"
            while self.pause_ev.is_set() and not self.stop_ev.wait(0.3):
                pass
            self.status = before

    def _one(self, page, vid, panel_ok):
        """-> (result, text or error, method, panel_raised). Blocked propagates."""
        errors, empty, panel_raised = [], False, False
        for method in (("browser", "fallback") if panel_ok else ("fallback",)):
            try:
                text = self.methods[method](page, vid)
            except youtube.Blocked:
                raise
            except Exception as e:
                errors.append(f"{method}: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
                panel_raised |= method == "browser"
                continue
            if text:
                return "saved", text, method, panel_raised
            empty = True
            errors.append(f"{method}: empty")
        return ("no_transcript" if empty else "failed"), "; ".join(errors), None, panel_raised

    def _record(self, v, result, text, method):
        vid = v["id"]
        if result == "saved":
            meta = {"url": f"https://www.youtube.com/watch?v={vid}", "platform": "youtube", "title": v["title"],
                    "channel": self.state["channel"], "date_saved": date.today().isoformat(), "method": method}
            transcribe._save(self.folder / f"youtube-{vid}.txt", meta, text)
            self.last = v["title"] or vid
        self.state["results"][vid] = result
        write_json(self.state_path, self.state)
        self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} {vid} {result} {method or text}")

    def _slow_down(self, why: str):
        if self.fast:
            self.fast, (self.gap, self.rest) = False, self._safe
            self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} slowing down after video {self.i + 1}: {why}")

    def _probe(self) -> bool:
        """Blocked: retry the same video every `probe` seconds. False if stopped first."""
        self.status = "Paused: YouTube rate limit"
        v = self.queue[self.i]
        while True:
            self.retry_at = time.time() + self.probe
            if self.stop_ev.wait(self.probe):
                return False
            try:
                with self.open_session() as page:
                    result, text, method, _ = self._one(page, v["id"], True)
            except youtube.Blocked:
                self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} {v['id']} still blocked")
                continue
            self._record(v, result, text, method)
            self.i += 1
            return True

    def run(self):
        try:
            while self.i < len(self.queue) and not self.stop_ev.is_set():
                self.status = "Running"
                end, blocked = min(self.i + self.batch, len(self.queue)), False
                with self.open_session() as page:
                    streak = 0
                    while self.i < end:
                        self._hold()
                        if self.stop_ev.is_set():
                            break
                        v, t0 = self.queue[self.i], time.monotonic()
                        try:
                            result, text, method, raised = self._one(page, v["id"], streak < 3)
                        except youtube.Blocked:
                            blocked = True
                            break
                        if streak < 3:  # once switched to clicking, stay switched for this batch
                            streak = streak + 1 if raised else 0
                            if streak == 3:
                                self._slow_down("3 fast-method failures in a row")
                        self._record(v, result, text, method)
                        self._times.append(time.monotonic() - t0)
                        self.i += 1
                        if self.i < end and self.stop_ev.wait(self.gap):
                            break
                if blocked:
                    if self.fast:  # fast mode is an experiment: a hard block is the result, don't wait it out
                        self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} hard block at video {self.i + 1}, stopping")
                        self.status = "Stopped: rate limit, resume later"
                        return
                    if not self._probe():
                        break
                    continue
                if self.i < len(self.queue) and not self.stop_ev.is_set():
                    self.status = "Resting"
                    self.retry_at = time.time() + self.rest
                    self.stop_ev.wait(self.rest)
            self.status = "Stopped" if self.i < len(self.queue) else "Done"
        except Exception as e:
            self.log(traceback.format_exc())
            self.status = f"Error: {str(e).splitlines()[0] if str(e) else type(e).__name__}"


# --- window -------------------------------------------------------------------

def fmt_eta(seconds: int) -> str:
    return f"about {seconds / 3600:.1f} h" if seconds >= 5400 else f"about {max(1, round(seconds / 60))} min"


class Window:
    def __init__(self, worker: Worker, thread: threading.Thread):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.w, self.thread, self.closing = tk, worker, thread, False
        self.root = root = tk.Tk()
        root.title("video-memory")
        root.attributes("-topmost", True)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.stop)
        f = ttk.Frame(root, padding=14)
        f.pack(fill="both")
        head = ttk.Frame(f)
        head.pack(fill="x")
        ttk.Label(head, text=worker.state["channel"], font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Label(head, text=worker.state["range"], foreground="#666").pack(side="right")
        self.bar = ttk.Progressbar(f, length=300, maximum=max(1, worker.counts()["total"]))
        self.bar.pack(fill="x", pady=(10, 4))
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.count = ttk.Label(row)
        self.count.pack(side="left")
        self.eta = ttk.Label(row, foreground="#666")
        self.eta.pack(side="right")
        self.pill = tk.Label(f, padx=8, pady=2, anchor="w")
        self.pill.pack(anchor="w", pady=(8, 4))
        self.last = ttk.Label(f, foreground="#666", width=46)
        self.last.pack(anchor="w")
        btns = ttk.Frame(f)
        btns.pack(fill="x", pady=(10, 0))
        self.stop_btn = ttk.Button(btns, text="Stop", command=self.stop)
        self.stop_btn.pack(side="right")
        ttk.Button(btns, text="Open folder", command=lambda: os.startfile(worker.folder)).pack(side="right", padx=6)
        self.pause_btn = ttk.Button(btns, text="Pause", command=self.toggle_pause)
        self.pause_btn.pack(side="right")
        root.update_idletasks()
        root.geometry(f"+{root.winfo_screenwidth() - root.winfo_width() - 24}"
                      f"+{root.winfo_screenheight() - root.winfo_height() - 80}")
        self.tick()

    def toggle_pause(self):
        if self.w.pause_ev.is_set():
            self.w.pause_ev.clear()
            self.pause_btn.config(text="Pause")
        else:
            self.w.pause_ev.set()
            self.pause_btn.config(text="Resume")

    def stop(self):
        from tkinter import messagebox
        if not self.thread.is_alive():
            self.root.destroy()
        elif messagebox.askyesno("Stop the download?", "You can resume it later by asking for this creator again.",
                                 parent=self.root):
            self.w.pause_ev.clear()
            self.w.stop_ev.set()
            self.closing = True

    def tick(self):
        w, c, alive = self.w, self.w.counts(), self.thread.is_alive()
        self.bar.config(value=c["done"])
        self.count.config(text=f"{c['done']} of {c['total']}")
        status = w.status
        if self.closing:
            text, colors = "Stopping after the current video…", ("#eee", "#444")
        elif status == "Done":
            text = f"Done: {c['saved']} saved, {c['no_transcript']} had no transcript"
            text += f", {c['failed']} failed" if c["failed"] else ""
            colors = ("#e3f4e8", "#1d6b38")
        elif status.startswith("Stopped: rate"):
            text, colors = status, ("#fdf0d5", "#8a5a00")
        elif status.startswith("Paused: YouTube"):
            text, colors = f"{status} · retry {time.strftime('%H:%M', time.localtime(w.retry_at))}", ("#fdf0d5", "#8a5a00")
        elif status == "Resting":
            text, colors = f"Resting · back at {time.strftime('%H:%M', time.localtime(w.retry_at))}", ("#eee", "#444")
        elif status.startswith("Error"):
            text, colors = f"{status} (details in the .log file)", ("#fbe3e3", "#9b1c1c")
        else:
            text, colors = status, (("#fdf0d5", "#8a5a00") if status.startswith("Paused") else ("#e3f4e8", "#1d6b38"))
        self.pill.config(text=text, bg=colors[0], fg=colors[1])
        self.eta.config(text=fmt_eta(w.eta_seconds()) + " left" if alive and status != "Done" else "")
        self.last.config(text=f"✓ {w.last}" if w.last else "")
        if not alive:
            self.pause_btn.state(["disabled"])
            self.stop_btn.config(text="Close")
            if self.closing:
                self.root.destroy()
                return
        self.root.after(500, self.tick)


# --- launcher and worker entry points -----------------------------------------

def try_lock(path: Path):
    """Hold a byte-range lock so two windows never download the same creator. None if already held."""
    import msvcrt
    f = open(path, "a+")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def browser_ok() -> bool:
    try:
        with youtube.session():
            return True
    except Exception:
        return False


def spawn(state_path: Path) -> None:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    cmd = [str(pyw if pyw.exists() else exe), str(Path(__file__).resolve()), "--worker", str(state_path)]
    base = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    for extra in (0x01000000, 0):  # CREATE_BREAKAWAY_FROM_JOB, so closing Claude doesn't kill it; not always allowed
        try:
            subprocess.Popen(cmd, creationflags=base | extra, close_fds=True, cwd=str(Path(__file__).parent),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            if not extra:
                raise


def worker_main(state_path: Path) -> int:
    log_path = state_path.with_suffix(".log")

    def log(line):
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line.rstrip() + "\n")

    try:
        lock = try_lock(state_path.with_suffix(".lock"))
        if not lock:
            return 0
        state = json.loads(state_path.read_text(encoding="utf-8"))
        w = Worker(state_path, state, state_path.parent, youtube.session, youtube.METHODS, log=log,
                   fast=state.get("pace") == "fast")
        log(f"{datetime.now():%Y-%m-%d %H:%M:%S} start: {len(w.queue)} to fetch")
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # keep the computer awake
        def run():
            try:
                w.run()
            finally:
                lock.close()  # a finished window left open must not block a new run for this creator

        t = threading.Thread(target=run, daemon=True)
        t.start()
        Window(w, t).root.mainloop()
        t.join(timeout=60)
        return 0
    except Exception:
        log(traceback.format_exc())
        return 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("channel", nargs="?")
    ap.add_argument("--since")
    ap.add_argument("--count", type=int)
    ap.add_argument("--worker")
    ap.add_argument("--fast", action="store_true")  # experimental pacing; the skill never passes it
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        print(__doc__)
        print("FAILED: bad arguments")
        return 1
    if a.worker:
        return worker_main(Path(a.worker))
    if bool(a.since) == bool(a.count):
        print("FAILED: give exactly one of --since YYYY-MM-DD or --count N")
        return 1
    try:
        since = date.fromisoformat(a.since) if a.since else None
    except ValueError:
        print(f"FAILED: --since must be YYYY-MM-DD, got {a.since}")
        return 1
    if a.count is not None and a.count < 1:
        print("FAILED: --count must be 1 or more")
        return 1
    cfg = vm_config.load()
    if not cfg:
        print("NOT_SET_UP: run the video-memory setup skill first")
        return 2
    try:
        tab, key = parse_channel(a.channel)
    except ValueError as e:
        print(f"FAILED: {e}. Give a channel link (youtube.com/@name) or an @handle")
        return 1

    folder = vm_config.folder(cfg) / "transcripts"
    folder.mkdir(parents=True, exist_ok=True)
    state_path = folder / f".channel-{key}.json"
    lock = try_lock(state_path.with_suffix(".lock"))
    if not lock:
        print(f"ALREADY_RUNNING: a window is already downloading {key}")
        return 0
    lock.close()
    if not browser_ok():
        print("NOT_SET_UP: the headless browser is missing or won't start")
        return 2
    try:
        name, entries = list_videos(tab)
    except Exception as e:
        print(f"FAILED: could not list the channel ({str(e).splitlines()[0] if str(e) else type(e).__name__})")
        return 1
    if not entries:
        print("NOTHING_TO_DO: the channel has no videos")
        return 0
    if a.count:
        entries, rng = entries[:a.count], f"last {a.count} videos"
    else:
        try:
            entries = cut_since(entries, since, lambda e: upload_date(e["id"]))
        except Exception as e:
            print(f"FAILED: could not read upload dates ({str(e).splitlines()[0] if str(e) else type(e).__name__})")
            return 1
        rng = f"since {since.isoformat()}"
        if not entries:
            print(f"NOTHING_TO_DO: no videos since {since.isoformat()}")
            return 0

    old = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    state = {"channel": name, "key": key, "range": rng, "videos": entries, "results": old.get("results", {}),
             "pace": "fast" if a.fast else "safe"}
    left = todo(state, folder)
    write_json(state_path, state)
    if not left:
        print(f"NOTHING_TO_DO: all {len(entries)} videos are already saved in {folder}")
        return 0
    try:
        spawn(state_path)
    except OSError as e:
        print(f"FAILED: could not start the download window ({e})")
        return 1
    w = Worker(state_path, state, folder, None, None, fast=a.fast)
    eta = fmt_eta(w.eta_seconds())
    done = len(entries) - len(left)
    if done:
        print(f"RESUMED: {done}/{len(entries)} already saved, {len(left)} to go, {eta}")
    else:
        print(f"STARTED: {len(left)} videos, {eta}")
    return 0


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console is cp1252
    sys.exit(main(sys.argv[1:]))
