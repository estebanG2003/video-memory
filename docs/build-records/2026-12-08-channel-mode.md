# Build record: channel mode (2026-12-08)

- **Spec and done bar:** [spec](../superpowers/specs/2026-12-08-channel-mode-design.md), [plan](../superpowers/plans/2026-12-08-channel-mode.md). Done = `channel.py <channel> --count 3` saves 3 transcripts through the detached worker with the window showing, and a second run resumes with nothing to do.
- **Owner:** main session · **Status:** in progress
- **Commits:** 7e687e8 (spec), d98acd2 (session split, plan), ad2e4bf (channel.py), then skill, README and lock fix
- **Kickoff state:** `public` branch, tree clean except an uncommitted README section. Windows 11, uv Python 3.14.9 with Tk 9.0, yt-dlp 2026.12.06. Execution: main session, inline, no delegation.

## Log

Append only. Tags: [DECISION] [DIFFICULTY] [DEAD-END] [NUMBER] [SURPRISE] [LEARNED] [HOOK]

### 2026-12-08

- [DECISION] One process with a detached relaunch, not a separate downloader and window. Closing asks to confirm, minimizing keeps running, resume covers crashes. Two processes would add a control file, reattach and stale-run detection for one benefit.
- [DECISION] Timings (batch 15, 10 s gap, 5 min rest, switch after 3 panel failures) copied from an earlier internal run of the same fetch methods: 208 transcripts, ~13.6 s per video while working, no hard blocks.
- [DECISION] No captions-API route in channel mode; it is the first route to be IP-blocked.
- [NUMBER] Launcher wall time: 26 s for `--count 3` (uv env, browser check, listing), 41 s for `--since 2026-11-25` on a 676-video channel (adds the binary-search date lookups). Per video in the worker: 12-13 s between saves including the 10 s gap, so ~2-3 s of fetching. 5 of 5 via the panel method.
- [NUMBER] Cutoff check: `--since 2026-11-25` kept 5 videos; last kept uploaded 2026-11-28, first dropped 2026-11-24.
- [DIFFICULTY] The finished window held the per-creator lock until closed, so asking again with a bigger range while it was open returned ALREADY_RUNNING. Reproduced live, fixed by releasing the lock when the download thread ends, verified live.
- [LEARNED] uv's script venv on Windows ships `pythonw.exe` next to `python.exe`, so the detached worker needs no console fallback in practice. tkinter is present in uv's Python 3.14.9 (Tk 9.0).
- [HOOK] Not tested live: the rate-limit pause/probe path, the 5-minute rest between batches (only unit-tested with fakes), and whether the window survives Claude Code closing (the launcher tries CREATE_BREAKAWAY_FROM_JOB first and falls back silently).
