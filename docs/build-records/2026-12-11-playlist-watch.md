# 2026-12-11: playlist watch

Spec: `docs/superpowers/specs/2026-12-11-playlist-watch-design.md`. Branch `playlist-watch` off `public`.

- **[decision]** Unlisted/Public playlist only, transcript only, Windows scheduled task polling every 30 min + at logon. User-approved. Watch Later is private and needs a login, which the plugin never uses; YouTube's WebSub push covers channel uploads only.
- **[decision]** Prior art: IFTTT/Zapier "new video in playlist" triggers run in the cloud and can't write a local folder. The playlist RSS feed caps at the newest 15, so the yt-dlp listing (`channel.list_videos`, already here) is used instead; it also does the first-run backfill.
- **[decision]** The sweep calls `transcribe.main` in-process per new video instead of reimplementing fetch + oEmbed + save.
- **[difficulty]** The plugin's install folder changes on every update (`cache/.../video-memory/<sha>`), so a task pointing at it goes stale. Fix: `add` copies the stdlib `watch_launch.py` to `~/.video-memory/`, which resolves the current `watch.py` from `installed_plugins.json`, then falls back to the path recorded at `add`.
- **[difficulty]** `on_disk` / `transcribe` didn't look in `recuts/`, so 390 transcripts set aside by channel runs would have been fetched again. One shared `vm_config.saved_youtube` now covers all three names; `channel.todo` marks a re-cut found on disk as `recut`, not `saved`.
- **[numbers]** Live: a public 11-video playlist listed in 2.7 s; 2 transcripts saved in 3.9 s; the second sweep took 0.0 s. Real task registered and fired: launcher → `uvw` → `--sweep`, Last Result 0, state written; then deleted and config restored.
- **[numbers]** 133 tests pass (10 new in `test_watch.py`), 4 live skipped.
- **[deferred]** Desktop pop-up per save; log rotation (one line per save, so tiny). Add if wanted.
