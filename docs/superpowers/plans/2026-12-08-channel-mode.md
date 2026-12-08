# Channel Mode Implementation Plan

> **For agentic workers:** executed inline in the session that wrote it (user asked for plan then immediate build). Steps use checkbox syntax.

**Goal:** `/video-memory:channel` saves every transcript in a YouTube creator's Videos tab back to a date or count, unattended, with a small progress window.

**Architecture:** One new script `scripts/channel.py`. Its launcher half validates, lists, cuts the range and writes a progress file, then relaunches itself detached as the worker half, which runs a download thread under a tkinter window. `youtube.py` gains a reusable browser session so a batch shares one browser.

**Tech Stack:** Python 3.10+ via `uv run --script`, Playwright (existing), yt-dlp (existing), tkinter (stdlib, verified in uv's Python 3.14.9 / Tk 9.0).

## Global Constraints

- Spec: `docs/superpowers/specs/2026-12-08-channel-mode-design.md`. Videos tab only, transcripts only, Windows.
- Timings: batch 15, 10 s between videos, 300 s rest between batches, switch to click after 3 panel failures in a row, probe every 300 s when blocked.
- Output file names and header identical to `transcribe.py` (`youtube-<id>.txt`, `render()`); bare `<id>.txt` counts as saved.
- No captions-API route in channel mode. No login, cookies, proxy.
- The single-video path (`youtube.fetch`) must behave exactly as before; `tests/test_youtube.py` stays green.
- Public repo: no personal names or private paths in code, comments, docs or commit messages.

---

### Task 1: Reusable browser session in `youtube.py`

**Files:** Modify `scripts/youtube.py` (`fetch`, new `session`, `METHODS`). Test: existing `tests/test_youtube.py`, `tests/test_live.py::test_youtube_fetch_long_video`.

**Produces:** `youtube.session()` — context manager yielding a Playwright `page` from a fresh headless browser (same UA, locale, viewport, image/font blocking as today). `youtube.METHODS = {"browser": _via_panel, "fallback": _via_click}`, each `fn(page, vid) -> str`.

- [ ] Move browser setup out of `fetch` into `session()`; `fetch` uses `with session() as page:` and iterates `METHODS`. Error collection and captions fallback unchanged.
- [ ] Run `uv run --no-project --with pytest --with playwright --with youtube-transcript-api python -m pytest tests/test_youtube.py -q` → pass. Run the live fetch test once.
- [ ] Commit.

### Task 2: Channel parsing, listing and date cutoff

**Files:** Create `scripts/channel.py` (top half). Test: `tests/test_channel.py`.

**Produces:**
- `parse_channel(arg: str) -> tuple[str, str]` → (`https://www.youtube.com/<path>/videos`, key). Accepts `@handle`, `youtube.com/@handle[/...]`, `/channel/UC…`, `/c/<name>`, `/user/<name>`. Key = handle without `@`, or the `UC…` id, or the name. `ValueError` otherwise.
- `list_videos(tab_url) -> tuple[str, list[dict]]` → (channel name, `[{"id", "title"}]` newest first) via `yt_dlp` `extract_flat`.
- `cut_since(entries, since: date, date_of) -> list` → binary search on newest-first list; `date_of(entry) -> date`; returns entries uploaded on or after `since`.
- `upload_date(vid) -> date` via `yt_dlp` single-video metadata.

- [ ] Tests: `cut_since` with fake dates — all newer, all older, cutoff after first, cutoff before last, empty list; counts lookups ≤ ceil(log2(n))+1. `parse_channel` for each accepted form and two rejects.
- [ ] Implement, tests pass, commit.

### Task 3: Download worker loop and progress file

**Files:** `scripts/channel.py` (middle). Test: `tests/test_channel.py`.

**Produces:** `class Worker(state_path, state, folder, open_session, methods, batch=15, gap=10, rest=300, probe=300, log=None)` with `run()`, `stop_ev`, `pause_ev`, readable `status`, `last`, `counts()`, `eta_seconds()`. `todo()` = videos not on disk and whose result is not `saved`/`no_transcript`. Results written atomically to the state file after every video. Blocked → status `Paused: YouTube rate limit`, probe the same video every `probe` s in a fresh session until it lands. Panel exception counts toward the 3-in-a-row switch; panel empty text + click failure = `no_transcript`; both raising = `failed`.

- [ ] Tests with a fake session (context manager yielding `None`) and fake methods, all timings 0: saves every id and writes files; switches to fallback-only after 3 panel exceptions in a batch and resets next batch; blocked then probe succeeds, nothing counted failed; `no_transcript` vs `failed` classification; resume skips `saved`, `no_transcript` and files on disk, retries `failed`; stop between videos.
- [ ] Implement, tests pass, commit.

### Task 4: Window, launcher, detach, skill, README

**Files:** `scripts/channel.py` (bottom: `Window`, `main`), create `skills/channel/SKILL.md`, modify `README.md` (one line under Use).

- [ ] `main` (launcher): config check (`NOT_SET_UP`), parse, list, cut (`--since`/`--count`), Chromium present check, lock check (`ALREADY_RUNNING`), write state, spawn `pythonw channel.py --worker <state path>` detached (fall back to `python.exe` + `CREATE_NO_WINDOW`; try `CREATE_BREAKAWAY_FROM_JOB` first), print `STARTED`/`RESUMED`/`NOTHING_TO_DO`.
- [ ] Worker mode: take the lock, keep-awake, start `Worker.run` on a thread, `Window` polls every 500 ms; close asks to confirm; Pause/Resume, Open folder, Stop; exceptions go to `.channel-<key>.log`.
- [ ] Skill: ask for missing creator/range, convert range to `--since`/`--count`, link-safety check, run, read last line.
- [ ] Live test: `--count 3` on a small channel, confirm 3 files, window renders (screenshot via PrintWindow), resume prints `NOTHING_TO_DO`.
- [ ] Commit.
