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

def make(tmp_path, ids, browser, fallback, results=None, batch=15):
    sessions = []

    def open_session():
        sessions.append(1)
        return contextlib.nullcontext(None)

    state = {"channel": "Chan", "key": "k", "range": "last 3 videos",
             "videos": [{"id": i, "title": f"T {i}"} for i in ids], "results": dict(results or {})}
    path = tmp_path / ".channel-k.json"
    lines = []
    w = channel.Worker(path, state, tmp_path, open_session, {"browser": browser, "fallback": fallback},
                       batch=batch, gap=0, rest=0, probe=0, log=lines.append)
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
    assert w.counts() == {"done": 3, "total": 5, "saved": 2, "no_transcript": 1, "failed": 1}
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
    # 2026-12-08: 60 videos, batch 15, gap 10, rest 300 took 1731 s with no rate-limit pauses
    w, _, _ = make(tmp_path, [f"v{n}" for n in range(60)], ok, boom)
    w.gap, w.rest = 10, 300
    assert abs(w.eta_seconds() - 1731) <= 30


def test_fast_pacing_slows_down_for_good_after_three_panel_failures(tmp_path):
    w, _, lines = make(tmp_path, [f"v{n}" for n in range(6)], boom, ok)
    w.fast, w._safe, w.gap, w.rest = True, (10, 300), 3, 0
    waits = []
    w.stop_ev.wait = lambda s: waits.append(s) or False
    w.run()
    assert waits == [3, 3, 10, 10, 10]  # gaps after v0,v1 fast; from the 3rd failure on, safe
    assert any("slowing down after video 3" in l for l in lines)
    assert not w.fast


def test_fast_pacing_stops_on_a_hard_block(tmp_path):
    def browser(page, vid):
        if vid == "b":
            raise youtube.Blocked("sorry")
        return ok(page, vid)

    w, _, lines = make(tmp_path, ["a", "b", "c"], browser, boom)
    w.fast, w._safe, w.gap, w.rest = True, (0, 0), 0, 0
    w.run()
    assert w.state["results"] == {"a": "saved"}  # b is not marked failed, so a resume retries it
    assert w.status == "Stopped: rate limit, resume later"
    assert any("hard block at video 2" in l for l in lines)
