# Channel mode — design

Save the transcripts of many videos from one YouTube creator in a single unattended run, with progress shown in a small window.

## Scope

- YouTube only, the channel's **Videos** tab only (no Shorts, no live streams).
- Transcripts only. No notes are written; the user can ask for notes on any saved video afterwards.
- Windows, same requirements as the rest of the plugin.
- Out of scope: Instagram/Facebook profiles, logged-in fetching, proxies, parallel workers, auto-restart at login.

## Starting a run

1. The user types `/video-memory:channel` or asks in plain words ("the last 2 years of @ycombinator", "the last 150 videos from <link>").
2. The skill asks only for what is missing: the creator (channel link or `@handle`) and the range. Claude turns any phrasing of the range ("last 2 years", "since March 2024", "last 150 videos") into exactly one of `--since YYYY-MM-DD` or `--count N`.
3. The skill applies the same link-safety check as the transcript skill to the channel argument, then runs:
   `uv run --quiet --script "<scripts>/channel.py" <channel> (--since YYYY-MM-DD | --count N)`
4. `channel.py` validates, lists the channel, applies the range, drops videos already saved, then relaunches itself detached (no console, `pythonw`) and prints one protocol line before exiting:
   - `STARTED: <n> videos, about <h> h` — the window is open.
   - `RESUMED: <done>/<n> already saved, <left> to go` — a progress file existed for this creator.
   - `NOTHING_TO_DO: <reason>` — zero videos in range, or all already saved.
   - `NOT_SET_UP`, `BLOCKED: ...`, `FAILED: ...` — same meaning as `transcribe.py`.
5. Claude tells the user the window shows progress and that closing it pauses the run for later.

## Listing and the date cutoff

- Listing: `yt-dlp --flat-playlist` on `https://www.youtube.com/<handle-or-channel>/videos`. Gives ids and titles newest first. This metadata endpoint kept working while transcript fetches were rate-limited.
- `--count N`: take the first N entries.
- `--since D`: the listing has no exact dates, so binary-search the newest-first list, fetching the real `upload_date` for one video per step (`yt-dlp` single-video metadata). About 8 lookups for a few hundred videos. Cut at the first video older than D.

## Download loop

All timings are from an earlier internal run of the same fetch methods (208 transcripts, 0 hard blocks, ~13.6 s per video while working).

- Batches of 15 videos, one headless browser per batch, 10 s between videos, 5 min rest between batches.
- Per video: the direct transcript-panel request first. After 3 panel failures in a row, use the click method for the rest of that batch.
- The captions-API route (`youtube-transcript-api`) is not used in channel mode: it is IP-blocked first and would waste time in a long run.
- `/sorry` block: status becomes "Paused: YouTube rate limit". Probe with one video every 5 min; resume the loop as soon as one succeeds. Never counted as a failure.
- Titles and channel name come from the listing, so no per-video oEmbed request.
- Output: same folder and names as the transcript skill, `<folder>/transcripts/youtube-<id>.txt`, same header format (`method` = `browser` or `fallback`). An existing `youtube-<id>.txt` or bare `<id>.txt` counts as saved.
- Keeps the computer awake while running (`SetThreadExecutionState`), released on finish, stop or crash.

## Window (tkinter, always on top)

- Shows: creator and range, progress bar, "47 of 184", time left, status pill (Running / Resting / Paused: rate limit / Paused by you / Done), last title saved.
- Buttons: Pause/Resume, Open folder, Stop.
- Closing the window asks "Stop the download? You can resume it later." Minimizing keeps it running.
- Done: "182 saved, 2 had no transcript." with Open folder.
- The download runs on a worker thread; the UI polls its state with `after()` and never blocks.

## Resume

- `<folder>/transcripts/.channel-<handle>.json` (`<handle>` is the `@handle` without `@`, or the `UC…` channel id when the link has no handle): channel, range, cutoff, ordered video list, and per-video result (`saved`, `no_transcript`, `failed`). Written atomically after every video.
- Asking for the same creator again reads it and continues. `no_transcript` is not retried; `failed` is retried once per run.
- A different range for the same creator rebuilds the list but keeps every video already on disk.

## Errors

- Run log: `<folder>/transcripts/.channel-<handle>.log`, one line per video with time, method and error text. The detached process has no console, so every exception goes here and the window shows its last line.
- Handled with a clear message: not set up, bad link, channel not found, zero videos in range, Chromium missing (checked before detaching), disk write failure (stops the run, keeps progress).

## Code changes

- `scripts/youtube.py`: split `fetch()` so a caller can open one browser and fetch several ids through it. `fetch(vid)` keeps its current behaviour for the single-video path.
- New `scripts/channel.py`: listing, cutoff search, loop, progress file, window, detach.
- New `skills/channel/SKILL.md`.
- `README.md`: one line under **Use**.

## Testing

- Cutoff binary search against a fake list with known dates (edges: all newer, all older, cutoff on the first and last item).
- Loop logic with a fake fetcher and fake clock: batch rests, switch to click after 3 failures, block → probe → resume, block never counted as failure.
- Resume from a fake progress file: skips saved and `no_transcript`, retries `failed`.
- One live test on a small channel with `--count 3`.
