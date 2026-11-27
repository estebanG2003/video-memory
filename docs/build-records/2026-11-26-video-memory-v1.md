# Build record: video-memory v1 (2026-11-26)

- **Spec and done bar:** [docs/superpowers/specs/2026-11-26-video-memory-design.md](../superpowers/specs/2026-11-26-video-memory-design.md). Done = a clean Windows account installs the plugin from one prompt, setup passes its end-to-end test (one YouTube link, one reel), and `notes` writes a note from a real link.
- **Owner:** main session · **Status:** in progress
- **Commits:** 77851b3 (spec)
- **Timings and usage:** [NUMBER] entries below; no AUDIT.md.
- **Kickoff state:** new repo, clean tree at 77851b3. Windows 11, RTX 3070, Claude Code 2.1.319, yt-dlp 2026.10.26, uv on PATH, ffmpeg 9.0.1. Execution: main session builds; no delegation planned.

## Delegation

| Task | Who built it | Model / effort | Subagents | Reviewed by | Outcome |
|---|---|---|---|---|---|

## Log

Append only. A correction is a new entry that names the one it corrects. Tags: [DECISION] [DIFFICULTY] [DEAD-END] [NUMBER] [SURPRISE] [LEARNED] [HOOK]

### 2026-11-26

- [DECISION] Two plugins, not one: video transcripts/notes here, search as a separate plugin later. Search is useful over any notes folder, not only video ones. Evidence: spec, "Out of scope".
- [DECISION] One catalog repo (`marketplace.json` only) whose entries point at one repo per plugin. The marketplace docs allow `github` and `git-subdir` sources and set no plugin limit. Evidence: code.claude.com/docs/en/plugin-marketplaces.
- [DECISION] No `version` field. With a fixed version, pushed commits never reach users. Auto-update is off by default, so setup turns it on. Evidence: same docs page.
- [DECISION] Python + `uv run` with inline dependencies, not a compiled rewrite. The time goes to network, Whisper (compiled C++ already) and the model writing the note, so a faster language buys milliseconds.
- [NUMBER] Facebook reel 64 s audio: yt-dlp logged-out download 2.5 s, Whisper small CUDA float16 2.4 s. Instagram reel 69 s: 2.7 s + 3.5 s. Model load 1.8 s. Experiment: a scratch `wtest.py`, not committed.
- [NUMBER] YouTube via headless browser: `get_panel` call 1.5-1.6 s per video, "Show transcript" click 6.6-7.3 s, byte-identical output on a 2,688-word video and a Short. Chromium headless shell download 124 MB.
- [SURPRISE] The route that was the fallback on Linux is 4x faster on Windows and gives the same text, so it becomes the primary.
- [LEARNED] `claude plugin marketplace add <dir>` and `claude plugin install` both work when Claude runs them from inside a session, so install can be one pasted prompt. Tested with a throwaway local marketplace, then removed.
- [DIFFICULTY] The Windows console mangled accented characters in printed transcripts. Write files as UTF-8 and never trust the console as a check.
- [HOOK] "Paste a reel, get a note in 5 seconds": the whole speech-to-text step on a consumer GPU took less time than the download.
- [DECISION] No ffmpeg in the install. faster-whisper decoded a 69 s `.m4a` with ffmpeg removed from PATH (PyAV bundles its own decoder), and yt-dlp's `ba/b` format needs no conversion. One fewer winget install and PATH refresh for a non-technical user.
- [DECISION] No SessionStart hook. Which shell runs a hook on Windows is unverified, and `transcribe.py` printing `NOT_SET_UP` (exit 2), which the skills answer by running setup, covers the same first-run case with no shell dependency.
- [DECISION] Skills find the scripts relative to their own base directory, which Claude Code shows when a skill loads, rather than relying on `${CLAUDE_PLUGIN_ROOT}` expanding inside SKILL.md (unverified).
- [DIFFICULTY] A fresh uv env resolves `av` 19.0.2, which dropped the `metadata_errors=` argument that faster-whisper 1.2.1 passes to `av.open()`: TypeError on every reel. The system Python had av 18.0.0 and worked. Pinned `av<19` in the script dependencies and the test command. Retirement trigger: a faster-whisper release that stops passing `metadata_errors`.
- [DIFFICULTY] The DLL-folder scan copied from a desktop dictation app (`site.getsitepackages()` + `nvidia/<lib>/bin`) finds nothing under `uv run --with`, because uv puts `--with` packages in a separate layer. CUDA failed with "cublas64_12.dll is not found" and the code fell back to the CPU silently, with the test still green. Fix: locate the folders with `importlib.util.find_spec("nvidia.cublas")`.
- [LEARNED] A device assertion of `device in ("cuda", "cpu")` can't catch a silent fallback. The GPU run now asserts `device == "cuda"`. The broken version passed the test suite and was only caught by printing the device by hand.
- [DIFFICULTY] Two reels in one process on the GPU hung past 3 minutes when each call built a new WhisperModel. Fixed with `functools.cache` on the loader (one model per process). Production runs one link per process, so this only bit the test, but the cache is correct behaviour anyway.
- [NUMBER] Reel on GPU after the fixes: 8.1 s first call (includes model load), 5.1 s with the model cached. CPU: 24-30 s for a 69 s reel. Live reel tests: GPU 2/2 in 14 s, CPU 2/2 in 41-48 s.
- [NUMBER] First GPU run in a new uv cache downloaded about 1 GB of CUDA wheels and took over 10 minutes with no output. Setup has to warn about this before starting.
- [SURPRISE] One CPU live run failed with no captured output, then 4 runs passed (2 with output captured to files). Unexplained; watch for it.
- [DELEGATION] Task 3 implementer hit the 5-hour usage limit after writing `audio.py` (matched the brief) and before running tests. The main session ran the tests and fixed the three bugs above instead of re-dispatching.
- [NUMBER] setup_check on the desktop, everything cached: SETUP OK in 12.6 s (YouTube `method: browser`, reel `method: whisper-cuda`). Facebook reel on CPU end to end: 21 s.
- [LEARNED] Review caught that the plan's own setup and transcribe code could end on a Python traceback in four places (uv missing, nvidia-smi hang, malformed transcript, write errors). For a non-technical user that's an unreadable failure, so both scripts now always end on a protocol line. Simulated uv missing: `SETUP FAILED: FileNotFoundError ...`.
- [NUMBER] Real session via `claude --plugin-dir . -p`: link → transcript → Spanish note in 50 s wall, note-writer confirmed on `claude-sonnet-5-5` (9/9 message records in its subagent transcript). Unconfigured machine: reached the setup question in 25 s.
- [SURPRISE] The note writer corrected Whisper's "Claude Corpse" to "Claude Corps" from context and flagged an unclear course name as "possibly misheard" instead of inventing one. So the note step absorbs most speech-to-text errors without a custom word list.
- [DIFFICULTY] Review found the skills could loop: NOT_SET_UP → setup → retry with no bound, even after SETUP FAILED. Bounded to one setup run per link.
- [LEARNED] The final whole-branch review (Opus) found what the five task reviews couldn't, because each issue sat between two pieces: the history still held the full name after the tip was scrubbed; the skill built a double-quoted shell command from a pasted link (`$(...)` expands); the note-writer had Bash while reading untrusted transcript text; setup depended on one third-party reel staying online; and the GPU re-run's child could fail with no protocol line. One fix pass handled all 11 items (d3a6b1a, 1f4faee, a527307): 35 unit tests pass, SETUP OK on CUDA, and a YouTube run no longer starts the GPU re-run.
- [DECISION] Publish as one root commit (orphan branch), not the build history. The history contains the owner's full name in an early LICENSE and private folder names in an early plan line. The full history stays in the private local branch `build/v1`.
- [NUMBER] GitHub install test: one pasted prompt ("Install the video-memory plugin from the estebanG2003/plugins marketplace, then set it up.") in a fresh `claude -p` session installed the plugin from GitHub (`Version: 75eb9d6eddd9`, the public commit) and reached setup's folder question in 37 s. No reload was needed between install and setup.
- [LEARNED] `claude plugin marketplace` has no auto-update flag (subcommands: add, list, remove, update). Auto-update stays a `/plugin` → Marketplaces toggle, which setup step 5 walks the user through.
