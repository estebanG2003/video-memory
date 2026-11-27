import pytest

import vm_config


@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/watch?v=jNQXAC9IVRw", "youtube"),
    ("https://youtu.be/jNQXAC9IVRw", "youtube"),
    ("https://m.youtube.com/shorts/jNQXAC9IVRw", "youtube"),
    ("https://www.instagram.com/reel/DfVRSAYoFPf/?utm_source=ig_web_copy_link", "instagram"),
    ("https://www.facebook.com/reel/2609455262867474", "facebook"),
    ("https://fb.watch/abc123/", "facebook"),
])
def test_platform_of(url, expected):
    assert vm_config.platform_of(url) == expected


@pytest.mark.parametrize("url", ["https://notyoutube.com/watch?v=jNQXAC9IVRw", "https://tiktok.com/@a/video/1", "hello"])
def test_platform_of_rejects(url):
    with pytest.raises(ValueError):
        vm_config.platform_of(url)


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=jNQXAC9IVRw&t=5",
    "https://youtu.be/jNQXAC9IVRw",
    "https://www.youtube.com/shorts/jNQXAC9IVRw",
])
def test_youtube_id(url):
    assert vm_config.youtube_id(url) == "jNQXAC9IVRw"


def test_youtube_id_rejects():
    with pytest.raises(ValueError):
        vm_config.youtube_id("https://www.youtube.com/@channel")


def test_load_missing_returns_none(tmp_path):
    assert vm_config.load(tmp_path / "nope.json") is None


def test_save_then_load(tmp_path):
    p = tmp_path / "sub" / "config.json"
    vm_config.save({"folder": "C:/x", "gpu": False}, p)
    assert vm_config.load(p) == {"folder": "C:/x", "gpu": False}


def test_folder_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("VM_FOLDER", str(tmp_path))
    assert vm_config.folder({"folder": "C:/elsewhere"}) == tmp_path
