import pytest

import audio
import transcribe
import vm_config


def test_render_header_order_and_unknowns():
    out = transcribe.render({"url": "u", "platform": "youtube", "title": "T\nx", "method": "browser"}, "hello")
    assert out == ("url: u\nplatform: youtube\ntitle: T x\nchannel: unknown\n"
                   "date_saved: unknown\nmethod: browser\nlanguage: unknown\nwords: 1\n\nhello\n")


def test_render_empty_text_is_no_speech():
    assert transcribe.render({}, "").endswith("\nwords: 0\n\nno speech detected\n")


def test_not_set_up(monkeypatch, capsys):
    monkeypatch.setattr(vm_config, "load", lambda path=None: None)
    assert transcribe.main(["https://youtu.be/jNQXAC9IVRw"]) == 2
    assert capsys.readouterr().out.strip().startswith("NOT_SET_UP")


def test_unsupported(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(vm_config, "load", lambda path=None: {"folder": str(tmp_path), "gpu": False})
    assert transcribe.main(["https://tiktok.com/@a/video/1"]) == 1
    assert capsys.readouterr().out.strip().startswith("UNSUPPORTED")


def test_existing_youtube_transcript_is_not_refetched(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(vm_config, "load", lambda path=None: {"folder": str(tmp_path), "gpu": False})
    (tmp_path / "transcripts").mkdir()
    (tmp_path / "transcripts" / "youtube-jNQXAC9IVRw.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(transcribe.youtube, "fetch", lambda vid: pytest.fail("refetched"))
    assert transcribe.main(["https://youtu.be/jNQXAC9IVRw"]) == 0
    assert "EXISTS:" in capsys.readouterr().out


def test_bare_id_transcript_counts_as_existing(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(vm_config, "load", lambda path=None: {"folder": str(tmp_path), "gpu": False})
    (tmp_path / "transcripts").mkdir()
    (tmp_path / "transcripts" / "jNQXAC9IVRw.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(transcribe.youtube, "fetch", lambda vid: pytest.fail("refetched"))
    assert transcribe.main(["https://youtu.be/jNQXAC9IVRw"]) == 0
    assert "jNQXAC9IVRw.txt" in capsys.readouterr().out


def test_blocked_retries_once_then_raises(monkeypatch):
    calls, sleeps = [], []

    def fake_download(url, workdir):
        calls.append(url)
        raise audio.Blocked("HTTP 429")

    monkeypatch.setattr(transcribe.audio, "download", fake_download)
    with pytest.raises(audio.Blocked):
        transcribe.download_with_retry("u", "w", sleep=sleeps.append)
    assert len(calls) == 2 and sleeps == [90]


IG = "https://www.instagram.com/reel/DfVRSAYoFPf/"


def _gpu_cfg(monkeypatch, tmp_path):
    monkeypatch.delenv("VM_GPU_ENV", raising=False)
    monkeypatch.setattr(vm_config, "load", lambda path=None: {"folder": str(tmp_path), "gpu": True})
    monkeypatch.setattr(vm_config, "uv_exe", lambda: "uv")


class _Done:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode


def test_gpu_child_with_protocol_line_is_returned(monkeypatch, capsys, tmp_path):
    _gpu_cfg(monkeypatch, tmp_path)
    monkeypatch.setattr(transcribe.subprocess, "run", lambda *a, **k: _Done("SAVED: x\n"))
    monkeypatch.setattr(transcribe.audio, "download", lambda *a: pytest.fail("ran in-process"))
    assert transcribe.main([IG]) == 0
    assert capsys.readouterr().out.strip() == "SAVED: x"


def test_gpu_child_without_protocol_line_falls_back_in_process(monkeypatch, capsys, tmp_path):
    _gpu_cfg(monkeypatch, tmp_path)
    monkeypatch.setattr(transcribe.subprocess, "run", lambda *a, **k: _Done("Traceback...\n", 1))
    monkeypatch.setattr(transcribe.audio, "download", lambda url, d: (tmp_path / "a.m4a", {"id": "X1", "title": "t"}))
    seen = {}

    def fake_transcribe(path, want_gpu):
        seen["gpu"] = want_gpu
        return "hola mundo", "es", "cpu"

    monkeypatch.setattr(transcribe.audio, "transcribe", fake_transcribe)
    assert transcribe.main([IG]) == 0
    cap = capsys.readouterr()
    assert "SAVED:" in cap.out and "using the processor" in cap.err and seen["gpu"] is False


def test_youtube_never_starts_gpu_rerun(monkeypatch, capsys, tmp_path):
    _gpu_cfg(monkeypatch, tmp_path)
    monkeypatch.setattr(transcribe.subprocess, "run", lambda *a, **k: pytest.fail("re-run started"))
    monkeypatch.setattr(transcribe.youtube, "fetch", lambda vid: ("hi there", "browser"))
    monkeypatch.setattr(transcribe.youtube, "oembed", lambda vid: ("T", "C"))
    assert transcribe.main(["https://youtu.be/jNQXAC9IVRw"]) == 0
    assert "SAVED:" in capsys.readouterr().out
