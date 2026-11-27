# video-memory

Paste a video link into Claude and get its transcript saved to a folder, plus a structured note if you want one. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels.

## Install

Open Claude Code (the Code tab in the Claude desktop app) and paste:

> Install the video-memory plugin from the estebanG2003/plugins marketplace, then set it up.

Setup asks one question (where to save things), then installs what it needs and tests itself. The first time takes a few minutes, or 10 or more on a computer with an NVIDIA graphics card.

**En español:**

> Instala el plugin video-memory del marketplace estebanG2003/plugins y luego configúralo.

## Use

- "Save the transcript of <link>": saves the transcript.
- "Make notes from <link>": saves the transcript and writes a note.
- Then ask anything about the video.

To ask across **all** your saved videos at once ("what do my videos say about pricing?"), add the [file-search](https://github.com/estebanG2003/file-search) plugin, give it this plugin's folder, and use `/file-search:ask`. It answers from every video and lists which ones it used.

## What it does on your computer

- For Instagram and Facebook, it downloads the video's audio while logged out. For YouTube, it reads the transcript YouTube already has. It never uses your accounts.
- Speech-to-text runs on your computer, on the graphics card if there's an NVIDIA one, otherwise on the processor.
- Everything is saved in the folder you choose. Nothing is uploaded anywhere except your conversation with Claude.

## Requirements

Windows, and Claude Code from a paid Claude plan. Setup installs [uv](https://docs.astral.sh/uv/) and a headless browser (124 MB). The speech model (~500 MB) downloads on first use, plus about 1 GB of graphics libraries on computers with an NVIDIA graphics card.

## License

MIT
