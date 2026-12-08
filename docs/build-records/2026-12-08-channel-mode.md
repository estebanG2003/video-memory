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
- [NUMBER] First real run (60-clip experiment sample, MoreMozi): 1731 s, 60/60 saved, 0 rate-limit blocks, all via the panel method. Inside a batch: 14.46 s between saves (n=56), so ~4.5 s fetch + 10 s gap. Rests measured 304-305 s. The old estimate said 39 min.
- [DIFFICULTY] The ETA formula double-counted the gap (the 14 s constant already included it) and charged a gap after each batch's last video, which goes straight into the rest. Fixed: SECONDS_PER_VIDEO = 4.5 (fetch only), gaps = left - batches. Predicts 1730 s for the run above. The estimate assumes no rate-limit pauses.
- [SURPRISE] Launching the worker from a `uv run --with` environment fails: the detached pythonw has no playwright (ModuleNotFoundError in the log). The skill's real path, `uv run --script channel.py`, is unaffected. Only matters for hand-launched runs.
- [DECISION] Experimental `--fast` pacing (3 s gaps, no rests, safe pacing for the rest of the run after the first warning: 3 panel failures in a row or the rate-limit page). Not passed by the skill; users keep the safe pacing until a live test shows the block rate. Projected 60 videos in ~7.5 min vs 29.
- [DECISION] In fast mode a hard block (rate-limit page) ends the run instead of probing. The block is the experiment's result; waiting 35-105 min for it to clear adds time, not information, and keeps the IP blocked for single-video use. Safe mode still probes every 5 min.
- [NUMBER] First `--fast` run (200 random MoreMozi clips): 12:28:41 to 12:47:19, 18.6 min. 198 saved, 2 no transcript, 0 slow-downs, 0 hard blocks, all via the panel method. Safe pacing would have been ~111 min by the calibrated formula. One run, one IP, one time of day: not yet enough to make fast the default.
