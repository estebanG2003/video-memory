# 2026-12-09: ask moves from library into video-memory

- **[decision]** `/library:ask` becomes `/video-memory:ask`. Saving videos and asking them is one story, so it ships as one plugin; library keeps find/open. Setup no longer asks which folder holds the transcripts: the skill passes video-memory's own folder.
- **[decision]** The search engine is a copy of library's `fsearch.py` as `scripts/search.py`, with two changes: its index lives in `~/.video-memory/search`, and `recuts/` folders are skipped. Two copies to keep in step was judged cheaper than users having to install and wire two plugins.
- **[difficulty]** Indexing a folder that held channel re-cuts put the duplicates back into answers (one of three results in a test). The `recuts` skip fixes it; `test_recuts_folder_is_skipped` covers it.
- **[numbers]** 117 tests pass (31 search tests copied from library plus the recuts one).
