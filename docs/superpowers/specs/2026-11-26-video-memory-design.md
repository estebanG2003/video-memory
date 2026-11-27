# video-memory — design

A Claude Code plugin: paste a video link, get its transcript saved to a folder, and optionally a structured note written from it. Built for a non-technical Windows user who runs Claude Code from the Claude desktop app.

## Skills

| Skill | Input | Output |
|---|---|---|
| `video-memory:transcript` | One video link | `<folder>/transcripts/<platform>-<id>.txt` |
| `video-memory:notes` | One video link | The transcript (via `transcript`), then `<folder>/notes/<date> - <title>.md` |
| `video-memory:setup` | None | Dependencies installed, config written, end-to-end test passed |

The user never types setup. The install prompt ends with "then set it up", and any later run on an unconfigured machine prints NOT_SET_UP, which the skills answer by running setup. No SessionStart hook: a hook's shell on Windows is unverified, and the NOT_SET_UP path covers the same case.

## Supported links and how each is transcribed

| Link | Method, in order |
|---|---|
| YouTube video, YouTube Short | 1. Headless browser opens the watch page and calls YouTube's own `get_panel` transcript endpoint from inside it (no login). 2. Headless browser clicks "Show transcript" and reads the panel. 3. `youtube-transcript-api` captions. |
| Instagram reel, Facebook video/reel | Download with yt-dlp, logged out and without cookies → faster-whisper (it decodes the file itself). |

- **Whisper device:** CUDA float16 first, CPU int8 fallback. Before importing faster_whisper, the pip `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` DLL folders are added to the search path. Load is proven by decoding 1 s of silence, because missing DLLs only fail on the first decode. The model is `small`, multilingual. The transcript header records which device ran.
- **Blocked downloads** (login wall, HTTP 401/403/429, captcha): one retry after ~90 s, then stop and tell the user plainly. Never ask for or use a login.
- **No speech** (music-only reel): write `no speech detected`. That is a valid result, not a failure.

## Transcript file format

```
url: <link>
platform: youtube | instagram | facebook
title: <title or caption first line>
channel: <channel/handle>
date_saved: YYYY-MM-DD
method: browser | fallback | captions | whisper-cuda | whisper-cpu
language: <code>
words: <count of words in the text, 0 for no speech>

<transcript text>
```

## Notes

Note writing reuses the existing youtube-notes / youtube-notes-long skill rules (core insight, frameworks, takeaways, quotes, tags, `[[wikilinks]]`). The long variant kicks in past ~40,000 words. The notes step runs as a plugin agent pinned to Sonnet, because writing from a transcript doesn't need the top model. The note is written in the transcript's language.

## Config

There is one JSON file in the user's home folder (`~/.video-memory/config.json`) holding `folder` and `gpu` (bool, detected). It lives outside the plugin directory so plugin updates can't wipe it.

## Setup

1. Ask for the output folder. Default: a `Videos` folder inside the user's notes folder, if one is apparent.
2. Check and install, in order: `uv` and Playwright's Chromium headless shell (124 MB). No ffmpeg: faster-whisper decodes `.m4a` itself, verified with ffmpeg off PATH. Python packages are declared inline in each script (PEP 723), so `uv run` installs them on first use.
3. Detect an NVIDIA GPU (`nvidia-smi`). Install the CUDA pip packages only when one is present.
4. Enable plugin auto-update for this marketplace. It is off by default, and without it pushed fixes never arrive.
5. End-to-end test: one known YouTube video and one known public reel. Both transcript files must exist and be non-empty, and the device used is printed.

## Distribution

- `estebanG2003/plugins`: the marketplace catalog (`marketplace.json` only). Each entry points at its plugin's own repo.
- `estebanG2003/video-memory`: this plugin. Public. There is no `version` field, so every commit reaches users.
- Install is one prompt in the Code tab: *"Install the video-memory plugin from the estebanG2003/plugins marketplace, then set it up."* Claude runs `claude plugin marketplace add estebanG2003/plugins` and `claude plugin install video-memory@<marketplace-name>`.
- The repo never holds transcripts, notes, or personal paths.

## Build order

1. Transcript scripts, tested on Windows (both platforms, GPU and CPU paths).
2. The `transcript` and `notes` skills.
3. `setup`.
4. Catalog repo.
5. Clean-install test on a Windows account that has never had the dependencies.

## Out of scope (v1)

Cloud speech-to-text. Search across saved transcripts (a separate future plugin). TikTok. Logged-in downloads. Batch/channel ingestion.

## Unverified assumptions

- Whether the user's notes folder is an Obsidian vault is unconfirmed. Not required: everything is plain Markdown, and `[[wikilinks]]` just read as plain text outside Obsidian.

## Verified 2026-11-26 (Windows 11, RTX 3070)

- Facebook reel and Instagram reel: yt-dlp logged out, audio only (`-f ba/b`), ~2.5 s each. Whisper `small` on CUDA: 64 s of audio in 2.4 s, 69 s in 3.5 s, after a 1.8 s model load. Language was auto-detected correctly (es, en).
- `claude plugin marketplace add <local dir>` and `claude plugin install` both succeed when Claude runs them from inside a session. Installing from GitHub is not yet tested.
- YouTube, both browser methods (from an earlier Linux build), via `uv run --with playwright` plus `playwright install chromium` (124 MB). A 2,688-word video and a Short both worked. `get_panel` took 1.5-1.6 s per video and the "Show transcript" click took 6.6-7.3 s, with byte-identical output, so `get_panel` goes first. These are new Windows versions; the Linux files are not copied, because their user agent says Linux and their docs name box paths.
- Print transcripts as UTF-8. The Windows console mangled accented characters when printing.
