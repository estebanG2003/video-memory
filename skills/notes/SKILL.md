---
name: notes
description: Turn a video link into a structured note (core insight, frameworks, takeaways, quotes, tags), saving the transcript too. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels. Use when the user pastes one of these links and wants notes, a summary, or wants it added to their notes.
---

Reply to the user in the language they write in.

1. Get the transcript by following the transcript skill's steps 1-3, including its rule to run setup at most once (`../transcript/SKILL.md` from this skill's base directory). Stop if it doesn't end in `SAVED:` or `EXISTS:`.
2. Read `%USERPROFILE%\.video-memory\config.json` (`~/.video-memory/config.json` in Git Bash) for `folder`. The notes folder is `<folder>/notes`.
3. Dispatch the `video-memory:note-writer` agent with: the transcript path, the notes folder, today's date (YYYY-MM-DD), and the absolute paths of `references/note-rules.md` and `references/long-note-rules.md` under this skill's base directory.
   If the agent returns a line starting with `FAILED`, show it and stop.
4. Tell the user the note's path and its one-line core insight (read it from the saved file). Offer to answer questions about the video using the transcript. If the file-search plugin is installed, mention that `/file-search:ask` can answer across all their saved videos at once.
