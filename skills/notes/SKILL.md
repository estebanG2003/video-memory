---
name: notes
description: Turn a video link into a structured note (core insight, frameworks, takeaways, quotes, tags), saving the transcript too. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels. Use when the user pastes one of these links and wants notes, a summary, or wants it added to their notes. Also use when the user pastes a transcript's text instead of a link (no link, or the link failed).
---

Reply to the user in the language they write in.

**Pasted transcript instead of a link:** skip step 1. If the title, link or channel isn't in the message, ask for them once in a single question, and use `unknown` for anything the user doesn't have. Read `folder` as in step 2, then save the text to `<folder>/transcripts/pasted-<YYYY-MM-DD>-<title>.txt` (title cleaned like a note filename; add ` (2)` if it exists), UTF-8, starting with this header and a blank line:
`url: <link or unknown>` / `platform: pasted` / `title: <title>` / `channel: <channel>` / `date_saved: <today>` / `method: pasted` / `language: <language of the text>` / `words: <word count, split on whitespace>`, one per line. Then continue at step 2 with that file as the transcript path.

1. Get the transcript by following the transcript skill's steps 1-3, including its rule to run setup at most once (`../transcript/SKILL.md` from this skill's base directory). Stop if it doesn't end in `SAVED:` or `EXISTS:`.
2. Read `%USERPROFILE%\.video-memory\config.json` (`~/.video-memory/config.json` in Git Bash) for `folder`. The notes folder is `<folder>/notes`.
3. Dispatch the `video-memory:note-writer` agent with: the transcript path, the notes folder, today's date (YYYY-MM-DD), and the absolute paths of `references/note-rules.md` and `references/long-note-rules.md` under this skill's base directory.
   If the agent returns a line starting with `FAILED`, show it and stop.
4. Tell the user the note's path and its one-line core insight (read it from the saved file). Offer to answer questions about the video using the transcript. If the library plugin is installed, mention that `/library:ask` can answer across all their saved videos at once.
