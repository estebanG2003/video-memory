# Playlist watch: design

**Goal:** saving a YouTube video to a chosen playlist (phone or computer) puts its transcript in the transcripts folder without anyone asking Claude.

## Decisions (user-approved 2026-12-11)
- The playlist must be **Unlisted or Public**. Private playlists and Watch Later need a login; the plugin never uses accounts.
- **Transcript only.** No note, no Claude call: plain script, no usage spent.
- **Trigger = polling.** YouTube has no push for playlist additions (WebSub covers channel uploads only and needs a public server). A Windows scheduled task `video-memory-watch` runs every 30 minutes and at logon; missed runs start when available; a run already in progress blocks a second one.

## Pieces
1. `scripts/watch.py`
   - `add <playlist link>`: parse `list=` id (refuse `WL`/`LL` and anything not `[A-Za-z0-9_-]`), list it once (fails → `FAILED`, tell the user to set it Unlisted), store `{id, title}` in config `watch`, register the task, start one sweep now. Prints `WATCHING: <title> · <n> videos, <m> not saved yet`.
   - `remove <link | all>`: drop from config; no playlists left → delete the task. Prints `STOPPED: ...`.
   - `status`: playlists, last check time, task present or not, last 5 log lines.
   - `--sweep` (the task): for each playlist, list via `channel.list_videos`, keep videos not saved and with fewer than 3 failures, save each with `transcribe.main([url])`. Exit 3 (blocked) stops the sweep; the next run retries.
2. `scripts/watch_launch.py`, copied to `~/.video-memory/` by `add`. The task runs this stable copy, because the plugin's install folder changes on every update. It finds the current `watch.py` (installed plugin path from `~/.claude/plugins/installed_plugins.json`, else the path recorded at `add`) and runs `--sweep` through `uvw` (no console window).
3. `skills/watch/SKILL.md`: maps "watch my playlist / stop watching / what am I watching" onto the three commands.
4. **Already-saved check:** `vm_config.saved_youtube(folder, vid)` returns the existing file among `youtube-<id>.txt`, `<id>.txt`, `recuts/youtube-<id>.txt`. `channel.on_disk` and `transcribe.main` both use it, so the 390 re-cuts set aside by channel runs are never fetched again by any path.

## State
- `~/.video-memory/config.json` → `watch: [{id, title}]`, `watch_script: <path>`.
- `~/.video-memory/watch-state.json` → `{last_check, fails: {vid: n}}`.
- `~/.video-memory/watch.log` → one line per save, failure, block, or error.

## Out of scope
- Notes, desktop pop-ups, removing videos from the playlist (needs login), other machines (the task is per computer).
- The older Youtube Notes Bridge cache is not checked (3 of its 428 transcripts aren't already in the folder).

## Tests
- Unit: link parsing, the pick-new rule (saved / re-cut / failed 3 times skipped), sweep stop on blocked and fail counting with fakes, launcher path resolution, task XML.
- Live: `add` against a real public playlist with `VM_FOLDER` pointed at a temp folder, then one sweep.
