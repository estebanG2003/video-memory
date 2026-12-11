---
name: setup
description: Set up video-memory on this computer. Use right after the plugin is installed, when the user asks to set it up, or when the transcript or notes skill reports NOT_SET_UP.
---

Reply to the user in the language they write in. Keep each message short; the user is not technical.

1. Check `uv --version`. If it fails, install uv:
   `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   From then on, if `uv` is still not found in this session, use `%USERPROFILE%\.local\bin\uv.exe`.
2. Ask the user one question: where to save transcripts and notes. If they keep their notes in a folder (look for one that contains many `.md` files in Documents or OneDrive), suggest a `Videos` folder inside it. Otherwise suggest `Documents\Video Memory`.
3. Run, from this skill's base directory, the script two folders up in `scripts/`:
   `uv run --quiet --script "<scripts>/setup_check.py" --folder "<chosen folder>"`
   It installs the browser, detects the graphics card and tests one YouTube video and one reel. The first time can take 10 minutes or more on a computer with an NVIDIA graphics card (about 1 GB of graphics libraries) with little output in between. Tell the user that before starting, so they don't think it froze.
4. If the last line is `SETUP OK`, tell the user it's ready and that they can paste any YouTube, Instagram or Facebook link. If it is `SETUP FAILED: ...`, show the message and stop.
5. Turn on updates. Run `claude plugin marketplace list`, then guide the user to `/plugin` → Marketplaces → this marketplace → enable auto-update. Fixes don't arrive without it.
6. End by telling the user what they can do now, in their language, as this short list:
   - `/video-memory:notes <link>`: saves the transcript and writes a note (main ideas, takeaways, quotes).
   - `/video-memory:transcript <link>`: saves only the transcript.
   - `/video-memory:channel`: saves many transcripts from one YouTube creator (for example the last 2 years), with a progress window.
   - `/video-memory:watch <playlist link>`: saves the transcript of every video they add to that YouTube playlist from then on, on its own.
   - `/video-memory:ask <question>`: asks across all their saved videos and says who said what, with links.
   - `/video-memory:setup`: runs this setup again, for example to change the folder.
   Add that they can also just paste a link and say what they want, and that after a note they can ask anything about the video.
