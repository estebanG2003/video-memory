---
name: channel
description: Save the transcripts of many videos from one YouTube creator in one go, back to a date or a number of videos, with a small progress window. Use when the user asks for "all the videos", "the last 2 years", "the last 150 videos" or similar from a YouTube channel, creator or @handle. For one video, use the transcript skill instead.
---

Reply to the user in the language they write in. Keep messages short; the user is not technical.

1. You need two things. Ask only for what's missing, in one message:
   - **The creator:** a channel link (`youtube.com/@name`, `/channel/…`, `/c/…`, `/user/…`) or an `@handle`. If they give only a name, ask for the link; it's under any of the creator's videos.
   - **How far back:** turn whatever they say into exactly one of:
     - a date: `--since YYYY-MM-DD` ("last 2 years" = today minus 2 years, "since March 2024" = `2024-03-01`), or
     - a number: `--count N` ("last 150 videos", "the 20 newest").
     If they say "everything" or "all", use `--count 5000`.
   Only the channel's regular videos are included, not Shorts or live streams. Say so if they ask for those.
2. Refuse the creator value when it contains whitespace or any of `'` `"` backtick `$` `;` `|` `&` `<` `>`, or doesn't start with `@`, `http://` or `https://`. Reply "That doesn't look like a YouTube channel" in the user's language and stop.
3. The scripts live two folders up from this skill's base directory, in `scripts/`. Run:
   `uv run --quiet --script "<scripts>/channel.py" '<creator>' --since <date>` (or `--count <N>`)
   If `uv` is not found, use `%USERPROFILE%\.local\bin\uv.exe` in its place. With `--since` it looks up a few upload dates first, which takes up to a minute.
4. Read the last line of output:
   - `STARTED: ...` or `RESUMED: ...`: tell the user a small window in the bottom-right corner shows progress, with the count and time left from that line. It runs on its own: they can keep working or close Claude. Closing the window asks before stopping, and asking again for the same creator later picks up where it stopped. Transcripts land in the same folder as single videos, so they can ask for notes on any of them afterwards.
   - `NOTHING_TO_DO: ...`: say why, in plain words.
   - `ALREADY_RUNNING: ...`: a window for this creator is already open; point them to it.
   - Starts with `NOT_SET_UP` (exit code 2): run the setup skill once. If it ends in `SETUP OK`, run step 3 one more time. Never run setup twice for one request.
   - `FAILED: ...`: show the message as it is and stop.
   - Anything else: show the last line as it is and stop.
5. If YouTube rate-limits the run, the window says so and retries on its own every 5 minutes. Never suggest a login, cookies or a proxy to get around it.
