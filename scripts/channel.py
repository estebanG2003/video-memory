# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "playwright>=1.48",
#   "yt-dlp>=2026.10.26",
#   "youtube-transcript-api>=1.2",
# ]
# ///
"""Save the transcripts of a YouTube creator's videos, back to a date or a count.

Usage: uv run --quiet --script channel.py <channel link or @handle> (--since YYYY-MM-DD | --count N | --new N)
       [--min-minutes M] [--skip-recuts [--stop-at-recuts P]] [--safe] [--close-when-done]
  --count N   the N newest videos (after --min-minutes), saved or not
  --new N     the N newest videos not saved yet, so a repeat run takes the next N
  --safe      slow pacing from the start; by default it starts fast and slows down a step at each YouTube warning
  --skip-recuts  set aside re-uploads of material already saved (clip channels): they go to recuts/, not the folder.
                 A re-cut is 35%+ already saved AND under ~5 min of new speech, so long videos are never set aside
  --stop-at-recuts P  with --skip-recuts: stop once P of the last 100 videos were re-cuts (the channel ran dry)
  --close-when-done  the window closes itself and the process exits when the run ends (for scripts)
Last line of output: STARTED / RESUMED / NOTHING_TO_DO / ALREADY_RUNNING, or NOT_SET_UP / FAILED.
The download itself runs detached, in a small window, so this command returns right away.
Exit: 0 started or nothing to do, 1 failed, 2 not set up.
"""
import argparse
import json
import math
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

# Fetch time alone, gap excluded. It varies 2.6x between runs: 4.5, 2.8, 3.4 and 1.7 s on four MoreMozi runs
# (2026-12-08/09, 60-754 videos). 3.0 is about the median. Only the launcher's estimate uses it; the window
# switches to the run's own average after 3 videos. Assumes no rate-limit pauses.
SECONDS_PER_VIDEO = 3.0
# Default pacing ladder, (gap, rest) in seconds: it starts on the first step and moves one step down at each
# YouTube warning (3 fast-method failures in a row, or the rate-limit page), ending on the safe pacing (10, 300).
# 3 s gaps: 1,454 fetches over 4 runs, 0 warnings. 1 s: 500 fetches, 0 warnings (2026-12-09). 0 s: added after.
LADDER = ((0, 0), (1, 0), (3, 0))
RECUT = 0.35  # share of a transcript's word 6-grams already saved: at or above = a re-cut. Calibrated on 30
# labeled MoreMozi clips (re-cuts >= 0.41, new <= 0.28); re-check it on a channel of another kind.
RECUT_NEW_MAX = 750  # ...and it adds fewer new 6-grams than this (~5 min of speech at ~150 words/min). A 3-hour
# lecture that is 40% covered by clips already saved still adds ~2 hours, so it is kept. On 422 MoreMozi re-cuts
# the median re-cut added 92 new 6-grams and 90% added under 490; the 32 over 750 were mostly 1-2.5 h videos.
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


def list_videos(tab_url: str, wanted=None, n: int | None = None,
                name=("channel", "uploader", "title")) -> tuple[str, list[dict]]:
    """-> (channel name, [{id, title, duration}] newest first). Uses the listing endpoint, not the watch pages.
    It streams page by page and stops once `n` entries pass `wanted(entry)` (all entries if n is None): the full
    listing of a 4,000-video channel takes about a minute, 250 entries about 7 s."""
    import yt_dlp
    opts = {"extract_flat": "in_playlist", "quiet": True, "no_warnings": True, "cachedir": False}
    entries, hits = [], 0
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(tab_url, download=False, process=False)  # process=False: entries is a generator
        for e in info.get("entries") or []:
            if not (e and re.fullmatch(r"[A-Za-z0-9_-]{11}", e.get("id") or "")):
                continue
            entries.append({"id": e["id"], "title": e.get("title") or "", "duration": e.get("duration")})
            hits += bool(wanted is None or wanted(entries[-1]))
            if n is not None and hits >= n:
                break
    return next((info[k] for k in name if info.get(k)), "unknown"), entries


def is_long(e: dict, min_minutes: float | None) -> bool:
    """A video with no listed duration counts as long: never dropped silently."""
    return not min_minutes or e.get("duration") is None or e["duration"] >= min_minutes * 60


def long_enough(entries: list, min_minutes: float | None) -> list:
    return [e for e in entries if is_long(e, min_minutes)]


def is_new(e: dict, results: dict, folder: Path) -> bool:
    """Never tried: not on disk and no result from an earlier run. A video that failed is skipped too, or one that
    always fails would take a slot on every repeat run; --count and --since retry it."""
    return not on_disk(folder, e["id"]) and e["id"] not in results


def take_new(entries: list, n: int, results: dict, folder: Path) -> list:
    return [e for e in entries if is_new(e, results, folder)][:n]


def grams(text: str) -> set[int]:
    """Word 6-grams of a transcript, header block (everything before the first blank line) dropped if present."""
    body = text.split("\n\n", 1)[-1] if text.startswith("url:") else text
    w = re.findall(r"[a-z0-9']+", body.lower())
    return {hash(" ".join(w[i:i + 6])) for i in range(len(w) - 5)}


def recut_score(g: set, ref) -> float:
    """Share of g already in ref (any container of grams)."""
    return sum(x in ref for x in g) / len(g) if g else 0.0


def best_match(g: set, ref: dict, files: list) -> tuple[str, float]:
    """The one saved file holding most of g, and that share. A high overall score with a low best share means
    scraps from many files (a compilation), not a re-upload of one clip."""
    hits = {}
    for x in g:
        if x in ref:
            hits[ref[x]] = hits.get(ref[x], 0) + 1
    if not hits:
        return "", 0.0
    i = max(hits, key=hits.get)
    return files[i], hits[i] / len(g)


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
    return vm_config.saved_youtube(folder, vid) is not None


def todo(state: dict, folder: Path) -> list[dict]:
    """Videos still to fetch. Ones already on disk (from any run or the single-video skill) count as saved."""
    results, left = state["results"], []
    for v in state["videos"]:
        have = vm_config.saved_youtube(folder, v["id"])
        if have:
            results[v["id"]] = "recut" if have.parent.name == "recuts" else "saved"
        elif results.get(v["id"]) not in ("saved", "no_transcript", "recut"):
            left.append(v)  # "failed" gets one more try per run
    return left


# --- download loop ------------------------------------------------------------

class Worker:
    def __init__(self, state_path, state, folder, open_session, methods,
                 batch=15, gap=10, rest=300, probe=300, log=None, fast=False, ladder=LADDER):
        self.state_path, self.state, self.folder = Path(state_path), state, Path(folder)
        self.open_session, self.methods = open_session, methods
        self.batch, self.probe = batch, probe
        # fast: walk down the ladder one step per YouTube warning; the last step (the safe pacing) is for good
        self.levels, self.level = (list(ladder) if fast else []) + [(gap, rest)], 0
        self.gap, self.rest = self.levels[0]
        self.ref, self.ref_files = None, []  # gram -> index into ref_files, only with skip_recuts
        self.window, self.stop_at, self.why = [], state.get("stop_at_recuts"), ""  # last 100 kept/re-cut verdicts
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

    @property
    def fast(self) -> bool:
        return self.level < len(self.levels) - 1

    def counts(self) -> dict:
        res = [self.state["results"].get(v["id"]) for v in self.state["videos"]]
        total = len(res)
        return {"done": total - (len(self.queue) - self.i), "total": total, "saved": res.count("saved"),
                "no_transcript": res.count("no_transcript"), "failed": res.count("failed"), "recut": res.count("recut")}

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
        errors, empty, panel_raised, caption_err = [], False, False, False
        order = ["browser", "fallback"] if panel_ok else ["fallback"]
        for method in order:
            try:
                text = self.methods[method](page, vid)
            except youtube.Blocked:
                raise
            except Exception as e:
                errors.append(f"{method}: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
                panel_raised |= method == "browser"
                caption_err |= method == "captions"  # unknown, not proven empty: "failed" gets retried later
                continue
            if text:
                return "saved", text, method, panel_raised
            empty = True
            errors.append(f"{method}: empty")
            if "captions" in self.methods and "captions" not in order:
                # Some videos have captions but no transcript panel (2026-12-09: 7 of 500, all retrieved this way).
                # Tried next, before the click (which can't work there), and only after an empty result: the
                # captions route is the first to be IP-blocked, so it never runs in bulk.
                order.insert(order.index(method) + 1, "captions")
        return ("no_transcript" if empty and not caption_err else "failed"), "; ".join(errors), None, panel_raised

    def _record(self, v, result, text, method):
        vid, note = v["id"], method or text
        if result == "saved":
            meta = {"url": f"https://www.youtube.com/watch?v={vid}", "platform": "youtube", "title": v["title"],
                    "channel": self.state["channel"], "date_saved": date.today().isoformat(), "method": method}
            out = self.folder / f"youtube-{vid}.txt"
            if self.ref is not None:
                g = grams(text)
                score = recut_score(g, self.ref)
                fresh = round(len(g) * (1 - score))
                src, share = best_match(g, self.ref, self.ref_files)
                note += f" {score:.2f} new {fresh}" + (f" best {src} {share:.2f}" if src else "")
                if score >= RECUT and fresh < RECUT_NEW_MAX:
                    result, out = "recut", self.folder / "recuts" / out.name
                    out.parent.mkdir(exist_ok=True)
                else:  # a second clip of the same call within this run is caught too
                    self.ref_files.append(out.name)
                    for x in g:
                        self.ref.setdefault(x, len(self.ref_files) - 1)
                self.window = (self.window + [result == "recut"])[-100:]
            transcribe._save(out, meta, text)
            self.last = v["title"] or vid
        self.state["results"][vid] = result
        write_json(self.state_path, self.state)
        self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} {vid} {result} {note}")

    def _load_ref(self):
        self.status = "Reading saved transcripts"
        self.ref, self.ref_files = {}, []
        for p in self.folder.glob("*.txt"):
            self.ref_files.append(p.name)
            for x in grams(p.read_text(encoding="utf-8", errors="replace")):
                self.ref.setdefault(x, len(self.ref_files) - 1)

    def mostly_recuts(self) -> bool:
        return bool(self.stop_at) and len(self.window) == 100 and sum(self.window) >= self.stop_at

    def _slow_down(self, why: str):
        if self.fast:
            self.level += 1
            self.gap, self.rest = self.levels[self.level]
            self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} slowing down after video {self.i + 1} "
                     f"to {self.gap} s gaps, {self.rest} s rests: {why}")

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
            if self.state.get("skip_recuts") and self.queue:
                self._load_ref()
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
                        if self.mostly_recuts():
                            self.why = f"Stopped: {sum(self.window)} of the last 100 were re-cuts"
                            self.log(f"{datetime.now():%Y-%m-%d %H:%M:%S} {self.why.lower()}, after video {self.i}")
                            self.stop_ev.set()
                        if self.i < end and self.stop_ev.wait(self.gap):
                            break
                if blocked:
                    self._slow_down("YouTube's rate-limit page")  # one step down, then wait the block out
                    if not self._probe():
                        break
                    continue
                if self.i < len(self.queue) and not self.stop_ev.is_set():
                    self.status = "Resting"
                    self.retry_at = time.time() + self.rest
                    self.stop_ev.wait(self.rest)
            self.status = self.why or ("Stopped" if self.i < len(self.queue) else "Done")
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
        kept = f" · {c['saved']} kept, {c['recut']} re-cuts" if w.state.get("skip_recuts") else ""
        self.count.config(text=f"{c['done']} of {c['total']}{kept}")
        status = w.status
        if self.closing:
            text, colors = "Stopping after the current video…", ("#eee", "#444")
        elif status == "Done":
            text = f"Done: {c['saved']} saved, {c['no_transcript']} had no transcript"
            text += f", {c['failed']} failed" if c["failed"] else ""
            text += f", {c['recut']} re-cuts set aside" if c["recut"] else ""
            colors = ("#e3f4e8", "#1d6b38")
        elif status.startswith("Stopped: ") and "re-cuts" in status:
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
            if self.closing or w.state.get("close_when_done"):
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
        methods = {**youtube.METHODS, "captions": lambda page, vid: youtube._via_captions(vid)}
        w = Worker(state_path, state, state_path.parent, youtube.session, methods, log=log,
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
    ap.add_argument("--new", type=int)
    ap.add_argument("--min-minutes", type=float)
    ap.add_argument("--worker")
    ap.add_argument("--safe", action="store_true")
    ap.add_argument("--skip-recuts", action="store_true")
    ap.add_argument("--stop-at-recuts", type=int)
    ap.add_argument("--close-when-done", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        print(__doc__)
        print("FAILED: bad arguments")
        return 1
    if a.worker:
        return worker_main(Path(a.worker))
    if sum(x is not None for x in (a.since, a.count, a.new)) != 1:
        print("FAILED: give exactly one of --since YYYY-MM-DD, --count N or --new N")
        return 1
    try:
        since = date.fromisoformat(a.since) if a.since else None
    except ValueError:
        print(f"FAILED: --since must be YYYY-MM-DD, got {a.since}")
        return 1
    for flag, n in (("--count", a.count), ("--new", a.new), ("--min-minutes", a.min_minutes)):
        if n is not None and not (0 < n < math.inf):
            print(f"FAILED: {flag} must be more than 0")
            return 1
    if a.stop_at_recuts is not None and not (a.skip_recuts and 1 <= a.stop_at_recuts <= 100):
        print("FAILED: --stop-at-recuts takes a percentage from 1 to 100, and needs --skip-recuts")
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
        results = json.loads(state_path.read_text(encoding="utf-8")).get("results", {})
    except (OSError, ValueError):
        results = {}  # missing or unreadable: files already on disk still count as saved
    try:
        if a.since:
            name, entries = list_videos(tab)
        elif a.count:
            name, entries = list_videos(tab, lambda e: is_long(e, a.min_minutes), a.count)
        else:
            name, entries = list_videos(tab, lambda e: is_long(e, a.min_minutes) and is_new(e, results, folder), a.new)
    except Exception as e:
        print(f"FAILED: could not list the channel ({str(e).splitlines()[0] if str(e) else type(e).__name__})")
        return 1
    if not entries:
        print("NOTHING_TO_DO: the channel has no videos")
        return 0
    entries = long_enough(entries, a.min_minutes)
    longer = f", {a.min_minutes:g} min+" if a.min_minutes else ""
    if not entries:
        print(f"NOTHING_TO_DO: no videos of {a.min_minutes:g} minutes or more")
        return 0
    if a.count:
        entries = entries[:a.count]
        rng = f"last {len(entries)} videos{longer}"
    elif a.new:
        entries = take_new(entries, a.new, results, folder)
        rng = f"next {len(entries)} new videos{longer}"
        if not entries:
            print(f"NOTHING_TO_DO: every video{longer} is already saved in {folder}")
            return 0
    else:
        try:
            entries = cut_since(entries, since, lambda e: upload_date(e["id"]))
        except Exception as e:
            print(f"FAILED: could not read upload dates ({str(e).splitlines()[0] if str(e) else type(e).__name__})")
            return 1
        rng = f"since {since.isoformat()}{longer}"
        if not entries:
            print(f"NOTHING_TO_DO: no videos since {since.isoformat()}")
            return 0

    state = {"channel": name, "key": key, "range": rng, "videos": entries, "results": results,
             "pace": "safe" if a.safe else "fast", "close_when_done": a.close_when_done,
             "skip_recuts": a.skip_recuts, "stop_at_recuts": a.stop_at_recuts}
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
    w = Worker(state_path, state, folder, None, None, fast=not a.safe)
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
