import contextlib
import json
from datetime import date

import pytest

import channel
import youtube


# --- parsing and cutoff ---------------------------------------------------

@pytest.mark.parametrize("arg,tab,key", [
    ("@ycombinator", "https://www.youtube.com/@ycombinator/videos", "ycombinator"),
    ("https://www.youtube.com/@Some.Name-1/shorts", "https://www.youtube.com/@Some.Name-1/videos", "Some.Name-1"),
    ("https://youtube.com/channel/UCcefcZRL2oaA_uBNeo5UOWg", "https://www.youtube.com/channel/UCcefcZRL2oaA_uBNeo5UOWg/videos",
     "UCcefcZRL2oaA_uBNeo5UOWg"),
    ("https://m.youtube.com/c/Foo?x=1", "https://www.youtube.com/c/Foo/videos", "Foo"),
    ("https://www.youtube.com/user/bar/", "https://www.youtube.com/user/bar/videos", "bar"),
])
def test_parse_channel_accepts(arg, tab, key):
    assert channel.parse_channel(arg) == (tab, key)


@pytest.mark.parametrize("arg", ["https://www.youtube.com/watch?v=jNQXAC9IVRw", "https://evil.com/@x", "ycombinator", ""])
def test_parse_channel_rejects(arg):
    with pytest.raises(ValueError):
        channel.parse_channel(arg)


def _cut(dates, since):
    calls = []

    def date_of(e):
        calls.append(e)
        return dates[e]

    return channel.cut_since(list(range(len(dates))), since, date_of), len(calls)


DATES = [date(2026, 12, 1), date(2026, 6, 1), date(2025, 6, 1), date(2024, 12, 1), date(2023, 1, 1)]


@pytest.mark.parametrize("since,want", [
    (date(2020, 1, 1), 5),       # all newer
    (date(2027, 1, 1), 0),       # all older
    (date(2026, 7, 1), 1),       # only the first
    (date(2023, 1, 2), 4),       # all but the last
    (date(2024, 12, 1), 4),      # same day counts as inside
])
def test_cut_since(since, want):
    got, lookups = _cut(DATES, since)
    assert got == list(range(want))
    assert lookups <= 3  # ceil(log2(5 + 1))


def test_cut_since_empty():
    assert _cut([], date(2024, 1, 1)) == ([], 0)


# --- worker -----------------------------------------------------------------

def make(tmp_path, ids, browser, fallback, results=None, batch=15, fast=False, ladder=(), gap=0, rest=0, extra=None):
    sessions = []

    def open_session():
        sessions.append(1)
        return contextlib.nullcontext(None)

    state = {"channel": "Chan", "key": "k", "range": "last 3 videos",
             "videos": [{"id": i, "title": f"T {i}"} for i in ids], "results": dict(results or {}), **(extra or {})}
    path = tmp_path / ".channel-k.json"
    lines = []
    w = channel.Worker(path, state, tmp_path, open_session, {"browser": browser, "fallback": fallback},
                       batch=batch, gap=gap, rest=rest, probe=0, log=lines.append, fast=fast, ladder=ladder)
    return w, sessions, lines


def ok(page, vid):
    return f"words of {vid}"


def boom(page, vid):
    raise RuntimeError("nope")


def test_saves_every_video_and_writes_state(tmp_path):
    w, sessions, _ = make(tmp_path, ["a", "b", "c"], ok, boom)
    w.run()
    for i in "abc":
        text = (tmp_path / f"youtube-{i}.txt").read_text(encoding="utf-8")
        assert f"title: T {i}" in text and "channel: Chan" in text and "method: browser" in text
        assert text.rstrip().endswith(f"words of {i}")
    assert json.loads((tmp_path / ".channel-k.json").read_text())["results"] == {"a": "saved", "b": "saved", "c": "saved"}
    assert w.status == "Done" and w.counts()["done"] == 3


def test_switches_to_click_after_three_panel_failures_then_resets(tmp_path):
    calls = []

    def browser(page, vid):
        calls.append(vid)
        raise RuntimeError("bot wall")

    ids = [f"v{n}" for n in range(8)]
    w, sessions, _ = make(tmp_path, ids, browser, ok, batch=5)
    w.run()
    assert calls == ["v0", "v1", "v2", "v5", "v6", "v7"]  # v3, v4 skip the panel; batch 2 retries it
    assert len(sessions) == 2
    assert all(w.state["results"][i] == "saved" for i in ids)


def test_blocked_probes_until_it_lands_and_is_not_a_failure(tmp_path):
    hits = {"n": 0}

    def browser(page, vid):
        if vid == "b" and hits["n"] < 2:
            hits["n"] += 1
            raise youtube.Blocked("sorry")
        return ok(page, vid)

    w, sessions, lines = make(tmp_path, ["a", "b", "c"], browser, boom)
    seen = []
    w.on_status = seen.append
    w.run()
    assert w.state["results"] == {"a": "saved", "b": "saved", "c": "saved"}
    assert any("rate limit" in s for s in seen)


def test_no_transcript_vs_failed(tmp_path):
    def browser(page, vid):
        if vid == "a":
            return ""
        raise RuntimeError("x")

    w, _, lines = make(tmp_path, ["a", "b"], browser, boom)
    w.run()
    assert w.state["results"] == {"a": "no_transcript", "b": "failed"}
    assert not (tmp_path / "youtube-a.txt").exists()
    assert any("b failed" in line for line in lines)


def test_resume_skips_done_and_retries_failed(tmp_path):
    (tmp_path / "d.txt").write_text("from another tool")
    calls = []

    def browser(page, vid):
        calls.append(vid)
        return ok(page, vid)

    w, _, _ = make(tmp_path, list("abcde"), browser, boom,
                   results={"a": "saved", "b": "no_transcript", "c": "failed"})
    assert [v["id"] for v in w.queue] == ["c", "e"]
    assert w.counts() == {"done": 3, "total": 5, "saved": 2, "no_transcript": 1, "failed": 1, "recut": 0}
    w.run()
    assert calls == ["c", "e"]


def test_stop_between_videos(tmp_path):
    holder = {}

    def browser(page, vid):
        holder["w"].stop_ev.set()
        return ok(page, vid)

    w, _, _ = make(tmp_path, ["a", "b", "c"], browser, boom)
    holder["w"] = w
    w.run()
    assert w.state["results"] == {"a": "saved"}
    assert w.status == "Stopped"


def test_eta_matches_the_calibration_run(tmp_path):
    # 2026-12-08: 60 videos, batch 15, gap 10, rest 300 took 1731 s; fetch time there was 4.5 s
    w, _, _ = make(tmp_path, [f"v{n}" for n in range(60)], ok, boom)
    w.gap, w.rest, w._times = 10, 300, [4.5] * 3
    assert abs(w.eta_seconds() - 1731) <= 30


def test_eta_default_matches_the_fast_run_within_a_third(tmp_path):
    # 2026-12-09: 754 videos at fast pacing (gap 3, no rests) took 3402 s; fetch time varies 2.6x between runs
    w, _, _ = make(tmp_path, [f"v{n}" for n in range(754)], ok, boom)
    w.gap, w.rest = 3, 0
    assert 3402 * 0.67 <= w.eta_seconds() <= 3402 * 1.5


def test_fast_pacing_slows_down_for_good_after_three_panel_failures(tmp_path):
    w, _, lines = make(tmp_path, [f"v{n}" for n in range(6)], boom, ok, fast=True, ladder=[(3, 0)], gap=10, rest=300)
    waits = []
    w.stop_ev.wait = lambda s: waits.append(s) or False
    w.run()
    assert waits == [3, 3, 10, 10, 10]  # gaps after v0,v1 fast; from the 3rd failure on, safe
    assert any("slowing down after video 3 to 10 s gaps" in l for l in lines)
    assert not w.fast


def test_ladder_steps_down_one_level_per_warning(tmp_path):
    hits = set()

    def flaky(page, vid):  # each block clears on the probe
        if vid in ("b", "d") and vid not in hits:
            hits.add(vid)
            raise youtube.Blocked("sorry")
        return ok(page, vid)

    w, _, lines = make(tmp_path, list("abcde"), flaky, boom, fast=True, ladder=[(1, 0), (3, 0)], gap=10, rest=300)
    waits = []
    w.stop_ev.wait = lambda s: waits.append(s) or False
    w.run()
    assert w.state["results"] == {i: "saved" for i in "abcde"}
    steps = [l.split("to ")[1].split(" s gaps")[0] for l in lines if "slowing down" in l]
    assert steps == ["3", "10"] and (w.gap, w.rest) == (10, 300)
    assert waits == [1, 0, 3, 0]  # 1 s gap, probe for b, 3 s gap, probe for d; e runs at the safe pacing


def test_fast_pacing_steps_down_on_a_hard_block_and_waits_it_out(tmp_path):
    hits = {"n": 0}

    def browser(page, vid):
        if vid == "b" and hits["n"] < 1:
            hits["n"] += 1
            raise youtube.Blocked("sorry")
        return ok(page, vid)

    w, _, lines = make(tmp_path, ["a", "b", "c"], browser, boom, fast=True, ladder=[(0, 0)])
    w.run()
    assert w.state["results"] == {"a": "saved", "b": "saved", "c": "saved"}
    assert w.status == "Done" and not w.fast
    assert any("slowing down after video 2" in l and "rate-limit page" in l for l in lines)


SPEECH = "so the thing about pricing is that you need to charge more than you think because the market rewards it "


def test_skip_recuts_sets_aside_reuploads_and_catches_repeats_within_the_run(tmp_path):
    (tmp_path / "youtube-old.txt").write_text("url: x\ntitle: old\n\n" + SPEECH * 3, encoding="utf-8")
    fresh = "a completely different talk about hiring your first salesperson and paying them on commission " * 3
    texts = {"a": SPEECH * 2, "b": fresh, "c": fresh}
    w, _, lines = make(tmp_path, list("abc"), lambda page, vid: texts[vid], boom, extra={"skip_recuts": True})
    w.run()
    assert w.state["results"] == {"a": "recut", "b": "saved", "c": "recut"}
    assert (tmp_path / "recuts" / "youtube-a.txt").exists() and not (tmp_path / "youtube-a.txt").exists()
    assert (tmp_path / "youtube-b.txt").exists() and (tmp_path / "recuts" / "youtube-c.txt").exists()
    assert any(" b saved browser 0.00 new " in l for l in lines) and any(" a recut browser 1.00 new 0" in l for l in lines)
    assert w.counts()["recut"] == 2


def test_recuts_are_done_on_the_next_run(tmp_path):
    w, _, _ = make(tmp_path, list("ab"), ok, boom, results={"a": "recut"})
    assert [v["id"] for v in w.queue] == ["b"]


def test_grams_drop_the_header_only_when_there_is_one():
    assert channel.grams("url: x\n\n" + SPEECH) == channel.grams(SPEECH)
    assert channel.grams("one two three four five six\n\nseven") != channel.grams("seven")


# --- launcher filters -------------------------------------------------------

def test_long_enough_keeps_unknown_durations():
    es = [{"id": "a", "duration": 60}, {"id": "b", "duration": 180}, {"id": "c", "duration": None}]
    assert [e["id"] for e in channel.long_enough(es, 3)] == ["b", "c"]
    assert channel.long_enough(es, None) == es


def test_take_new_skips_on_disk_and_every_earlier_result(tmp_path):
    (tmp_path / "youtube-a.txt").write_text("x")
    es = [{"id": i} for i in "abcdefg"]
    got = channel.take_new(es, 3, {"b": "saved", "c": "no_transcript", "d": "failed"}, tmp_path)
    assert [e["id"] for e in got] == ["e", "f", "g"]  # a video that always fails must not hog a slot


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    """main() with the channel listing, browser check and window spawn faked."""
    listing = [{"id": f"v{n:02d}", "title": "", "duration": 60 if n % 2 else 600} for n in range(12)]
    seen = {}

    def fake_list(tab, wanted=None, n=None):  # streams like the real one: stops once n entries pass `wanted`
        out, hits = [], 0
        for e in listing:
            out.append(e)
            hits += bool(wanted is None or wanted(e))
            if n is not None and hits >= n:
                break
        seen["listed"] = len(out)
        return "Chan", out

    monkeypatch.setattr(channel.vm_config, "load", lambda: {"folder": str(tmp_path)})
    monkeypatch.setattr(channel, "browser_ok", lambda: True)
    monkeypatch.setattr(channel, "list_videos", fake_list)
    monkeypatch.setattr(channel, "spawn", lambda p: seen.setdefault("spawned", p))

    def run(*args):
        assert channel.main(["@chan", *args]) == 0
        return json.loads((tmp_path / "transcripts" / ".channel-chan.json").read_text(encoding="utf-8")), seen
    return run, tmp_path / "transcripts"


def test_new_takes_the_next_unsaved_long_videos_at_fast_pacing(launcher, capsys):
    run, folder = launcher
    folder.mkdir()
    (folder / "youtube-v00.txt").write_text("x")
    state, seen = run("--new", "3", "--min-minutes", "3", "--close-when-done", "--skip-recuts")
    assert [v["id"] for v in state["videos"]] == ["v02", "v04", "v06"]
    assert state["pace"] == "fast" and state["close_when_done"] is True and state["skip_recuts"] is True
    assert seen["listed"] == 7 and "STARTED: 3 videos" in capsys.readouterr().out  # stopped at v06


def test_count_stops_the_listing_once_it_has_enough(launcher):
    run, _ = launcher
    state, seen = run("--count", "4", "--safe")
    assert seen["listed"] == 4 and len(state["videos"]) == 4 and state["pace"] == "safe"
    state, seen = run("--count", "4", "--min-minutes", "3")
    assert seen["listed"] == 7 and [v["id"] for v in state["videos"]] == ["v00", "v02", "v04", "v06"]


def test_filter_that_leaves_nothing_says_so(launcher, capsys):
    run, _ = launcher
    assert channel.main(["@chan", "--count", "5", "--min-minutes", "60"]) == 0
    assert "NOTHING_TO_DO: no videos of 60 minutes or more" in capsys.readouterr().out


def test_unreadable_progress_file_starts_fresh(launcher):
    run, folder = launcher
    folder.mkdir()
    (folder / ".channel-chan.json").write_text("{half")
    state, _ = run("--count", "2")
    assert state["results"] == {}


@pytest.mark.parametrize("args", [["--count", "3", "--new", "3"], ["--new", "0"], ["--count", "2", "--min-minutes", "-1"],
                                  ["--count", "2", "--min-minutes", "nan"], ["--count", "2", "--min-minutes", "inf"]])
def test_bad_ranges_fail(launcher, args, capsys):
    assert channel.main(["@chan", *args]) == 1
    assert "FAILED" in capsys.readouterr().out


def test_captions_rescue_a_video_with_no_panel_and_errors_stay_retryable(tmp_path):
    def empty(page, vid):
        return ""

    w, _, lines = make(tmp_path, ["a", "b", "c"], empty, boom)
    def captions(page, vid):
        if vid == "c":
            raise OSError("blocked")
        return {"a": "caption words", "b": ""}[vid]

    w.methods["captions"] = captions
    w.run()
    assert w.state["results"] == {"a": "saved", "b": "no_transcript", "c": "failed"}
    assert "method: captions" in (tmp_path / "youtube-a.txt").read_text(encoding="utf-8")


def test_captions_never_run_when_the_panel_raised(tmp_path):
    calls = []
    w, _, _ = make(tmp_path, ["a"], boom, boom)
    w.methods["captions"] = lambda page, vid: calls.append(vid) or "x"
    w.run()
    assert calls == [] and w.state["results"] == {"a": "failed"}


def test_empty_panel_goes_to_captions_before_the_click(tmp_path):
    clicks = []
    w, _, _ = make(tmp_path, ["a"], lambda page, vid: "", lambda page, vid: clicks.append(vid) or "click words")
    w.methods["captions"] = lambda page, vid: "caption words"
    w.run()
    assert clicks == [] and "method: captions" in (tmp_path / "youtube-a.txt").read_text(encoding="utf-8")


def test_recut_log_names_the_best_matching_file_and_a_compilation_shows_a_low_share(tmp_path):
    one = "first talk about pricing and why you should charge more than the market expects " * 2
    two = "second talk about hiring and why your first salesperson should be paid on commission " * 2
    (tmp_path / "youtube-p.txt").write_text("url: x\n\n" + one, encoding="utf-8")
    (tmp_path / "youtube-h.txt").write_text("url: x\n\n" + two, encoding="utf-8")
    texts = {"r": one, "c": one + two}
    w, _, lines = make(tmp_path, list("rc"), lambda page, vid: texts[vid], boom, extra={"skip_recuts": True})
    w.run()
    line = {l.split()[2]: l for l in lines}
    assert line["r"].endswith("recut browser 1.00 new 0 best youtube-p.txt 1.00")
    assert " best youtube-" in line["c"] and float(line["c"].split()[-1]) < 0.6  # compilation: split over 2 files


def test_stops_once_the_last_100_are_mostly_recuts(tmp_path):
    (tmp_path / "youtube-old.txt").write_text("url: x\n\n" + SPEECH * 3, encoding="utf-8")
    ids = [f"v{n:03d}" for n in range(130)]
    fresh = {i: f"unique words for clip {i} " + " ".join(f"w{i}x{k}" for k in range(12)) for i in ids[:10]}
    w, _, lines = make(tmp_path, ids, lambda page, vid: fresh.get(vid, SPEECH * 2), boom,
                       extra={"skip_recuts": True, "stop_at_recuts": 80})
    w.run()
    assert len(w.state["results"]) == 100  # 10 new then 90 re-cuts: 90 of the last 100 at video 100
    assert w.status == "Stopped: 90 of the last 100 were re-cuts"
    assert any("stopped: 90 of the last 100 were re-cuts, after video 100" in l for l in lines)


def test_no_auto_stop_without_a_full_window(tmp_path):
    (tmp_path / "youtube-old.txt").write_text("url: x\n\n" + SPEECH * 3, encoding="utf-8")
    w, _, _ = make(tmp_path, [f"v{n}" for n in range(50)], lambda page, vid: SPEECH, boom,
                   extra={"skip_recuts": True, "stop_at_recuts": 80})
    w.run()
    assert w.status == "Done" and w.counts()["recut"] == 50


@pytest.mark.parametrize("args", [["--new", "5", "--stop-at-recuts", "80"],
                                  ["--new", "5", "--skip-recuts", "--stop-at-recuts", "0"],
                                  ["--new", "5", "--skip-recuts", "--stop-at-recuts", "101"]])
def test_stop_at_recuts_needs_skip_recuts_and_a_percentage(launcher, args, capsys):
    assert channel.main(["@chan", *args]) == 1
    assert "--stop-at-recuts" in capsys.readouterr().out


def test_a_long_video_with_lots_of_new_speech_is_never_a_recut(tmp_path):
    clip = " ".join(f"held{k}" for k in range(1000))  # a clip already saved: 995 6-grams
    (tmp_path / "youtube-clip.txt").write_text("url: x\n\n" + clip, encoding="utf-8")
    lecture = clip + " " + " ".join(f"new{k}" for k in range(800))  # ~44% held, but ~800 new 6-grams
    rerun = clip + " " + " ".join(f"tail{k}" for k in range(300))   # ~77% held, ~300 new: a re-upload
    texts = {"lecture": lecture, "rerun": rerun}
    w, _, lines = make(tmp_path, ["lecture", "rerun"], lambda page, vid: texts[vid], boom, extra={"skip_recuts": True})
    w.run()
    assert w.state["results"] == {"lecture": "saved", "rerun": "recut"}
