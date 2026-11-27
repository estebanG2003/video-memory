---
name: transcript
description: Save the transcript of a video link as a text file. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels. Use when the user pastes one of these links and wants the transcript or wants to "save this video/reel". For a summary note, use the notes skill instead.
---

Reply to the user in the language they write in.

1. For an Instagram or Facebook link on a computer that has never run one, tell the user first that it may take several minutes: it downloads the speech model (~500 MB) and, on computers with an NVIDIA graphics card, about 1 GB of graphics libraries. After that it takes seconds.
2. The scripts live two folders up from this skill's base directory, in `scripts/`. Run:
   `uv run --quiet --script "<scripts>/transcribe.py" '<link>'`
   Before running, refuse when the link isn't one token starting with `http://` or `https://`, or contains any of `'` `"` backtick `$` `;` `|` `&` `<` `>` or whitespace. Reply "That doesn't look like a video link" in the user's language and stop.
   If `uv` is not found, use `%USERPROFILE%\.local\bin\uv.exe` in its place.
3. Read the last line of output:
   - `SAVED: <path>` or `EXISTS: <path>`: tell the user where the transcript is and offer to write a note from it.
   - Starts with `NOT_SET_UP` (exit code 2): run the setup skill once. If it ends in `SETUP OK`, run step 2 one more time. If setup fails, or the retry prints `NOT_SET_UP` again, show the message and stop. Never run setup twice for one link.
   - `BLOCKED: ...`: the site refused for now. Say so plainly: the video may be private, or try again in about 30 minutes. Never ask for a login or password, and never try one.
   - `UNSUPPORTED: ...`: say which sites work.
   - `FAILED: ...`: show the message as it is and stop.
   - Anything else: show the last line as it is and stop.
