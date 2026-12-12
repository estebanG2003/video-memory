import json
import xml.dom.minidom
from datetime import datetime, timedelta

import pytest

import channel
import vm_config
import watch
import watch_launch


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    for name, val in {"HOME": h, "STATE_PATH": h / "watch-state.json", "LOG_PATH": h / "watch.log",
                      "LAUNCHER": h / "watch_launch.py"}.items():
        monkeypatch.setattr(watch, name, val)
    return h


@pytest.mark.parametrize("link,pid", [
    ("https://www.youtube.com/playlist?list=PLabc_DEF-123", "PLabc_DEF-123"),
    ("https://m.youtube.com/watch?v=jNQXAC9IVRw&list=PLx1&index=2", "PLx1"),
    ("https://youtu.be/jNQXAC9IVRw?list=PLx2&si=q", "PLx2"),
])
def test_playlist_id_accepts(link, pid):
    assert watch.playlist_id(link) == pid


@pytest.mark.parametrize("link", ["https://evil.com/playlist?list=PLx", "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                                  "PLabc", "https://www.youtube.com/playlist?list=WL",
                                  "https://www.youtube.com/playlist?list=LL", ""])
def test_playlist_id_rejects(link):
    with pytest.raises(ValueError):
        watch.playlist_id(link)


def test_pick_new_skips_saved_recut_bare_and_given_up(tmp_path):
    (tmp_path / "recuts").mkdir()
    (tmp_path / "youtube-aaaaaaaaaaa.txt").write_text("x")
    (tmp_path / "bbbbbbbbbbb.txt").write_text("x")
    (tmp_path / "recuts" / "youtube-ccccccccccc.txt").write_text("x")
    now = datetime(2026, 12, 11, 12, 0)
    ago = lambda **kw: (now - timedelta(**kw)).isoformat()
    ids = ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc", "ddddddddddd", "eeeeeeeeeee", "fffffffffff", "ggggggggggg"]
    fails = {"ddddddddddd": {"n": 1, "first": ago(minutes=10), "last": ago(minutes=10)},  # waits 30 min
             "eeeeeeeeeee": {"n": 2, "first": ago(hours=3), "last": ago(hours=2, minutes=1)},  # 2 h wait over
             "fffffffffff": {"n": 9, "first": ago(days=8), "last": ago(days=2)}}  # failing for over a week
    assert [e["id"] for e in watch.pick_new([{"id": i} for i in ids], tmp_path, fails, now)] == \
        ["eeeeeeeeeee", "ggggggggggg"]


def test_recut_on_disk_counts_as_recut_in_channel_todo(tmp_path):
    (tmp_path / "recuts").mkdir()
    (tmp_path / "recuts" / "youtube-ccccccccccc.txt").write_text("x")
    state = {"videos": [{"id": "ccccccccccc"}], "results": {}}
    assert channel.todo(state, tmp_path) == []
    assert state["results"] == {"ccccccccccc": "recut"}


def _cfg(tmp_path):
    return {"folder": str(tmp_path / "vm"), "watch": [{"id": "PL1", "title": "One"}, {"id": "PL2", "title": "Two"}]}


def test_sweep_saves_counts_failures_and_stops_on_block(tmp_path, monkeypatch):
    monkeypatch.delenv("VM_FOLDER", raising=False)
    lists = {"PL1": [{"id": "aaaaaaaaaaa"}, {"id": "bbbbbbbbbbb"}], "PL2": [{"id": "ccccccccccc"}]}
    codes = {"aaaaaaaaaaa": 0, "bbbbbbbbbbb": 1, "ccccccccccc": 3}
    saved, lines = [], []

    def lister(url, name):
        assert name == ("title",)
        return "t", lists[url.split("list=")[1]]

    def save(url):
        vid = url[-11:]
        saved.append(vid)
        return codes[vid], "last"

    cfg = _cfg(tmp_path)
    assert watch.sweep(cfg, lister=lister, save=save, log=lines.append, reload=lambda: cfg) == 3
    assert saved == ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"]
    state = json.loads(watch.STATE_PATH.read_text())
    assert list(state["fails"]) == ["bbbbbbbbbbb"] and state["fails"]["bbbbbbbbbbb"]["n"] == 1
    assert state["last_check"]
    assert any("rate-limiting" in l for l in lines)


def test_sweep_skips_unreadable_playlist_and_keeps_going(tmp_path, monkeypatch):
    monkeypatch.delenv("VM_FOLDER", raising=False)
    saved, lines = [], []

    def lister(url, name):
        if "PL1" in url:
            raise RuntimeError("This playlist is private\nmore")
        return "t", [{"id": "ccccccccccc"}]

    cfg = _cfg(tmp_path)
    assert watch.sweep(cfg, lister=lister, save=lambda u: (saved.append(u), (0, "SAVED: x"))[1],
                       log=lines.append, reload=lambda: cfg) == 0
    assert len(saved) == 1
    assert "could not read the playlist (This playlist is private)" in lines[0]


def test_failed_video_backs_off_then_gives_up_after_a_week(tmp_path, monkeypatch):
    """Sweeps every 30 min for 9 days: a video with no captions yet is retried on a widening schedule, not dropped."""
    monkeypatch.delenv("VM_FOLDER", raising=False)
    cfg = {"folder": str(tmp_path / "vm"), "watch": [{"id": "PL1", "title": "One"}]}
    t, tries = datetime(2026, 12, 11, 12, 0), []
    for _ in range(9 * 48):
        watch.sweep(cfg, lister=lambda u, name: ("t", [{"id": "aaaaaaaaaaa"}]),
                    save=lambda u: (tries.append(t), (1, "FAILED: no transcript"))[1],
                    log=lambda l: None, reload=lambda: cfg, now=lambda: t)
        t += timedelta(minutes=30)
    gaps = [(b - a) / timedelta(hours=1) for a, b in zip(tries, tries[1:])]
    assert gaps[:4] == [0.5, 2, 6, 24] and set(gaps[3:]) == {24}
    assert tries[-1] - tries[0] <= timedelta(days=7)
    assert 8 <= len(tries) <= 10


def test_playlist_added_mid_sweep_is_swept_in_the_same_run(tmp_path, monkeypatch):
    monkeypatch.delenv("VM_FOLDER", raising=False)
    cfg = {"folder": str(tmp_path / "vm"), "watch": [{"id": "PL1", "title": "One"}]}
    later = {**cfg, "watch": cfg["watch"] + [{"id": "PL2", "title": "Two"}]}
    configs, listed = iter([cfg, later, later]), []

    def lister(url, name):
        listed.append(url[-3:])
        return "t", []

    assert watch.sweep(cfg, lister=lister, save=None, log=lambda l: None, reload=lambda: next(configs)) == 0
    assert listed == ["PL1", "PL2"]


def test_rate_limited_listing_stops_the_sweep(tmp_path, monkeypatch):
    monkeypatch.delenv("VM_FOLDER", raising=False)
    listed = []

    def lister(url, name):
        listed.append(url)
        raise RuntimeError("ERROR: HTTP Error 429: Too Many Requests")

    cfg = _cfg(tmp_path)
    assert watch.sweep(cfg, lister=lister, save=None, log=lambda l: None, reload=lambda: cfg) == 3
    assert len(listed) == 1


def test_task_xml_is_valid_and_has_both_triggers(tmp_path):
    x = watch.task_xml(r"C:\u\uvw.exe", tmp_path / "a&b" / "watch_launch.py", r"DOM\me", "2026-12-11T10:00:00")
    doc = xml.dom.minidom.parseString(x.replace('encoding="UTF-16"', 'encoding="UTF-8"'))
    assert doc.getElementsByTagName("LogonTrigger") and doc.getElementsByTagName("TimeTrigger")
    assert doc.getElementsByTagName("Interval")[0].firstChild.data == "PT30M"
    assert doc.getElementsByTagName("MultipleInstancesPolicy")[0].firstChild.data == "IgnoreNew"
    assert "a&b" in doc.getElementsByTagName("Arguments")[0].firstChild.data


def test_launcher_prefers_installed_plugin_then_recorded(tmp_path):
    inst = tmp_path / "inst"
    (inst / "scripts").mkdir(parents=True)
    recorded = tmp_path / "repo" / "watch.py"
    recorded.parent.mkdir()
    recorded.write_text("")
    installed = tmp_path / "installed_plugins.json"
    installed.write_text(json.dumps({"plugins": {"video-memory@m": [{"installPath": str(inst)}]}}))
    cfg = {"watch_script": str(recorded)}
    assert watch_launch.find_watch(cfg, installed) == recorded  # installed version predates watch.py
    (inst / "scripts" / "watch.py").write_text("")
    assert watch_launch.find_watch(cfg, installed) == inst / "scripts" / "watch.py"
    assert watch_launch.find_watch({}, tmp_path / "missing.json") is None


def test_add_rejects_unreadable_playlist_without_touching_config(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vm_config, "CONFIG_PATH", tmp_path / "config.json")

    def lister(url, name):
        raise RuntimeError("The playlist does not exist")

    assert watch.cmd_add({"folder": "x"}, "https://www.youtube.com/playlist?list=PLzz", lister=lister) == 1
    assert "Unlisted" in capsys.readouterr().out
    assert not (tmp_path / "config.json").exists()


def test_add_reports_task_failure_and_leaves_config_alone(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vm_config, "CONFIG_PATH", tmp_path / "config.json")

    def refuse(cfg):
        raise RuntimeError("could not create the scheduled task: Access is denied.")

    monkeypatch.setattr(watch, "register_task", refuse)
    code = watch.cmd_add({"folder": str(tmp_path)}, "https://www.youtube.com/playlist?list=PLzz",
                         lister=lambda u, name: ("Mine", []))
    assert code == 1
    assert capsys.readouterr().out.startswith("FAILED: could not create the scheduled task")
    assert not (tmp_path / "config.json").exists()


def test_transcribe_moves_an_asked_for_recut_back_into_the_folder(tmp_path, monkeypatch, capsys):
    import transcribe
    folder = tmp_path / "transcripts"
    (folder / "recuts").mkdir(parents=True)
    (folder / "recuts" / "youtube-jNQXAC9IVRw.txt").write_text("text")
    monkeypatch.setattr(vm_config, "load", lambda: {"folder": str(tmp_path)})
    monkeypatch.delenv("VM_FOLDER", raising=False)
    assert transcribe.main(["https://www.youtube.com/watch?v=jNQXAC9IVRw"]) == 0
    assert capsys.readouterr().out.strip() == f"EXISTS: {folder / 'youtube-jNQXAC9IVRw.txt'}"
    assert (folder / "youtube-jNQXAC9IVRw.txt").read_text() == "text"
    assert not (folder / "recuts" / "youtube-jNQXAC9IVRw.txt").exists()
