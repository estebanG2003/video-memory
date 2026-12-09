# video-memory

Paste a video link into Claude and get its transcript saved to a folder, plus a structured note if you want one. Then ask questions across every video you saved. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels.

## Install

Open Claude Code (the Code tab in the Claude desktop app) and paste:

> Install the video-memory plugin from the estebanG2003/plugins marketplace, then set it up.

Setup asks one question (where to save things), then installs what it needs and tests itself. The first time takes a few minutes, or 10 or more on a computer with an NVIDIA graphics card.

**En español:**

> Instala el plugin video-memory del marketplace estebanG2003/plugins y luego configúralo.

## Use

- "Save the transcript of <link>": saves the transcript.
- "Make notes from <link>": saves the transcript and writes a note.
- "Save the last 2 years of <YouTube channel>" (or "the last 150 videos"): saves every transcript in the channel's Videos tab, with a small window showing progress. It runs on its own: about an hour per 500 videos, longer if YouTube asks it to slow down. Ask for "the next 100" to get only videos you don't have yet, "only videos over 3 minutes" to skip short clips, or "skip re-uploads" to set aside clips of material you already have.
- Then ask anything about the video.
- "/video-memory:ask what do my videos say about pricing?" asks across **all** your saved videos at once. It answers in one voice, says who said what, and lists the videos it used. The first time, it reads your folder, which can take a few minutes for thousands of videos. Ask it to "also search <folder>" to include other transcripts you already have. If those don't say who's speaking, put a `file-search-sources.json` file in their folder, like `{"talk-01.txt": {"who": "Ana Ruiz", "title": "Pricing talk", "url": "https://youtu.be/abc"}}`.

## What it does on your computer

- For Instagram and Facebook, it downloads the video's audio while logged out. For YouTube, it reads the transcript YouTube already has. It never uses your accounts.
- Speech-to-text runs on your computer, on the graphics card if there's an NVIDIA one, otherwise on the processor.
- Everything is saved in the folder you choose. The search index for asking questions stays in a `.video-memory` folder in your user folder. Nothing is uploaded anywhere except your conversation with Claude.

## Personal use only

This plugin is for saving videos to your own notes. Don't republish the transcripts or use them commercially without the creator's permission.

YouTube's Terms of Service don't allow automated access or downloading without its permission. Each site's terms are yours to follow. If a site rate-limits you, the plugin stops and tells you. Wait it out.

## Requirements

Windows, and Claude Code from a paid Claude plan. Setup installs [uv](https://docs.astral.sh/uv/) and a headless browser (124 MB). The speech model (~500 MB) downloads on first use, plus about 1 GB of graphics libraries on computers with an NVIDIA graphics card.

## License

MIT
