# Build record: channel mode (2026-12-08)

- **Spec and done bar:** [spec](../superpowers/specs/2026-12-08-channel-mode-design.md), [plan](../superpowers/plans/2026-12-08-channel-mode.md). Done = `channel.py <channel> --count 3` saves 3 transcripts through the detached worker with the window showing, and a second run resumes with nothing to do.
- **Owner:** main session · **Status:** in progress
- **Commits:** 7e687e8 (spec)
- **Kickoff state:** `public` branch, tree clean except an uncommitted README section. Windows 11, uv Python 3.14.9 with Tk 9.0, yt-dlp 2026.12.06. Execution: main session, inline, no delegation.

## Log

Append only. Tags: [DECISION] [DIFFICULTY] [DEAD-END] [NUMBER] [SURPRISE] [LEARNED] [HOOK]

### 2026-12-08

- [DECISION] One process with a detached relaunch, not a separate downloader and window. Closing asks to confirm, minimizing keeps running, resume covers crashes. Two processes would add a control file, reattach and stale-run detection for one benefit.
- [DECISION] Timings (batch 15, 10 s gap, 5 min rest, switch after 3 panel failures) copied from an earlier internal run of the same fetch methods: 208 transcripts, ~13.6 s per video while working, no hard blocks.
- [DECISION] No captions-API route in channel mode; it is the first route to be IP-blocked.
