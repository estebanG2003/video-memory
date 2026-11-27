import os

import pytest

live = pytest.mark.skipif(os.environ.get("VM_LIVE") != "1", reason="set VM_LIVE=1 for network tests")


@live
def test_youtube_fetch_long_video():
    text, method = __import__("youtube").fetch("LP7bfT4vOlo")
    assert method == "browser"
    assert len(text.split()) > 2000
    assert text.startswith("In 1945")


@live
def test_youtube_oembed():
    title, channel = __import__("youtube").oembed("jNQXAC9IVRw")
    assert title == "Me at the zoo"
    assert channel


@live
@pytest.mark.parametrize("url,needle,lang", [
    ("https://www.instagram.com/reel/DfVRSAYoFPf/", "script", "en"),
    ("https://www.facebook.com/reel/2609455262867474", "beca", "es"),
])
def test_reel_download_and_transcribe(tmp_path, url, needle, lang):
    import audio
    path, info = audio.download(url, str(tmp_path))
    assert path.exists() and path.stat().st_size > 10_000
    assert info["id"]
    text, language, device = audio.transcribe(path, want_gpu=os.environ.get("VM_GPU") == "1")
    assert needle in text.lower()
    assert language == lang
    # a silent CPU fallback must fail the GPU run, not pass it
    assert device == ("cuda" if os.environ.get("VM_GPU") == "1" else "cpu")
