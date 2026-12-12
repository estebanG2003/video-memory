---
name: watch
description: Watch a YouTube playlist so every video the user adds to it gets its transcript saved automatically, without asking Claude. Use when the user says "watch my playlist", "save anything I add to this playlist", "auto-save my saved videos", "stop watching", or asks what playlists are being watched or whether the watch is working.
---

Reply to the user in the language they write in. Keep messages short; the user is not technical.

The scripts live two folders up from this skill's base directory, in `scripts/`. If `uv` is not found, use `%USERPROFILE%\.local\bin\uv.exe` in its place.

1. Pick the command:
   - Start watching: `uv run --quiet --script "<scripts>/watch.py" add '<playlist link>'`
   - Stop: `uv run --quiet --script "<scripts>/watch.py" remove '<playlist link>'` (or `remove all`)
   - "What am I watching", "is it working": `uv run --quiet --script "<scripts>/watch.py" status`
   For add or remove without a link, ask for it: in YouTube, open the playlist, tap Share, copy the link.
   If they mean Watch Later or Liked videos, explain before running anything: those are private to their account and this never logs in. They should make a new playlist, set it to **Unlisted**, and save videos there instead of Watch Later.
2. Refuse a link that contains whitespace or any of `'` `"` backtick `$` `;` `|` `<` `>`, or doesn't start with `https://` (shared links carry `&si=...`; that's fine inside the single quotes). Reply "That doesn't look like a YouTube playlist link" in the user's language and stop.
3. Read the last line of output:
   - `WATCHING: ...`: tell them it's on. Any video they save to that playlist (phone or computer) gets its transcript saved within 30 minutes while this computer is on, or right after they next log in. What's already in the playlist is being saved now. Only transcripts, no notes: they can ask for notes on any video later. It only works on this computer.
   - `STOPPED: ...`: confirm, in plain words.
   - `STATUS: ...`: summarise the playlists, last check and recent activity in plain words. If the task is MISSING, offer to run add again. A video that fails (often a brand-new upload whose captions aren't ready) is retried over the next week; if some were given up on, adding the playlist again retries them.
   - Starts with `NOT_SET_UP` (exit code 2): run the setup skill once. If it ends in `SETUP OK`, run the command one more time. Never run setup twice for one request.
   - `FAILED: ...`: show the message as it is. If it says to set the playlist to Unlisted, explain: in YouTube, open the playlist, tap the three dots or pencil, Privacy, Unlisted.
   - Anything else: show the last line as it is and stop.
4. If YouTube rate-limits a check, it stops and tries again on the next one, 30 minutes later. Never suggest a login, cookies or a proxy to get around it.
