# video-memory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Claude Code plugin that saves the transcript of a YouTube, Instagram or Facebook link to a folder and can write a structured note from it.

**Architecture:** Three Python scripts run with `uv run --script` (inline PEP 723 dependencies, so nothing is pip-installed by hand). `transcribe.py` is the single entry point that the skills call. It routes YouTube to a headless-browser transcript fetch, and Instagram/Facebook to a yt-dlp audio download plus faster-whisper. Three skills wrap it: `transcript`, `notes` (which hands the note writing to a Sonnet-pinned plugin agent) and `setup`. A separate catalog repo lists the plugin.

**Tech Stack:** Python 3.10+, uv, Playwright (Chromium headless shell), yt-dlp (as a library), faster-whisper (`small`), youtube-transcript-api, pytest. No ffmpeg: faster-whisper decodes `.m4a` itself (verified 2026-11-26 with ffmpeg off PATH).

## Global Constraints

- Platform: Windows 11 first. Every path goes through `pathlib`. Every file is written with `encoding="utf-8"`, and transcripts with `newline="\n"`.
- Never use a login, cookies or a real browser profile. Playwright always launches a fresh in-memory profile.
- Config: `~/.video-memory/config.json` holding `{"folder": "<abs path>", "gpu": true|false}`. The env var `VM_FOLDER` overrides `folder` (used by the setup test).
- Output: `<folder>/transcripts/<platform>-<id>.txt` and `<folder>/notes/YYYY-MM-DD - <title>.md`.
- Whisper: model `small`. CUDA float16 first when `gpu` is true, CPU int8 fallback, load proven by decoding 1 s of silence.
- GPU packages: `nvidia-cublas-cu12>=12,<13` and `nvidia-cudnn-cu12>=9,<10`. They're added with `--with` only when `gpu` is true.
- `transcribe.py` stdout protocol, last line: `SAVED: <path>` | `EXISTS: <path>` | `NOT_SET_UP: ...` | `BLOCKED: ...` | `UNSUPPORTED: ...` | `FAILED: ...`. Exit codes: 0 saved/exists, 1 failed/unsupported, 2 not set up, 3 blocked.
- No `version` field in `plugin.json`.
- Public repo: no personal names (beyond the GitHub username), no personal paths, no transcripts committed. Commits use the GitHub noreply email already set in this repo's local git config.
- Test command (run from the repo root), referred to below as **TEST**:
  `uv run --no-project --with pytest --with playwright --with yt-dlp --with faster-whisper --with "av<19" --with youtube-transcript-api pytest -q`
  Live network tests run only when `VM_LIVE=1` is set.

## File Structure

```
video-memory/
├── .claude-plugin/plugin.json          # plugin manifest
├── LICENSE                             # MIT
├── README.md                           # install prompt, what it does (human-facing)
├── agents/note-writer.md               # Sonnet agent that writes one note
├── scripts/
│   ├── vm_config.py                    # config, link → platform/id, uv path (stdlib)
│   ├── youtube.py                      # YouTube transcript: get_panel → click panel → captions
│   ├── audio.py                        # yt-dlp audio download + faster-whisper GPU/CPU
│   ├── transcribe.py                   # CLI entry the skills call
│   └── setup_check.py                  # setup: config, browser, GPU detect, end-to-end test
├── skills/
│   ├── transcript/SKILL.md
│   ├── notes/SKILL.md
│   ├── notes/references/note-rules.md       # copied from the existing youtube-notes skill
│   ├── notes/references/long-note-rules.md  # copied from youtube-notes-long
│   └── setup/SKILL.md
└── tests/
    ├── conftest.py
    ├── test_vm_config.py
    ├── test_youtube.py
    ├── test_transcribe.py
    └── test_live.py
```

---

### Task 1: Manifest, config module, spec update

**Files:**
- Create: `.claude-plugin/plugin.json`, `LICENSE`, `scripts/vm_config.py`, `tests/conftest.py`, `tests/test_vm_config.py`
- Modify: `docs/superpowers/specs/2026-11-26-video-memory-design.md`

**Interfaces:**
- Produces: `vm_config.CONFIG_PATH: Path`, `load(path: Path | None = None) -> dict | None`, `save(cfg: dict, path: Path | None = None) -> None`, `platform_of(url: str) -> str` (`"youtube" | "instagram" | "facebook"`, raises `ValueError`), `youtube_id(url: str) -> str` (raises `ValueError`), `uv_exe() -> str`, `folder(cfg: dict) -> Path`.

- [ ] **Step 1: Update the spec to match two verified simplifications**

In `docs/superpowers/specs/2026-11-26-video-memory-design.md`:
- In "Skills", replace the sentence starting "The user never types `setup`." with: `The user never types setup. The install prompt ends with "then set it up", and any later run on an unconfigured machine prints NOT_SET_UP, which the skills answer by running setup. No SessionStart hook: a hook's shell on Windows is unverified, and the NOT_SET_UP path covers the same case.`
- In "Setup" step 2, replace `` `uv`, `ffmpeg` (winget), yt-dlp, Playwright Chromium (~150 MB) `` with `` `uv` and Playwright's Chromium headless shell (124 MB). No ffmpeg: faster-whisper decodes `.m4a` itself, verified with ffmpeg off PATH ``.

- [ ] **Step 2: Write the manifest and license**

`.claude-plugin/plugin.json`:
```json
{
  "name": "video-memory",
  "description": "Save the transcript of a YouTube, Instagram or Facebook video and turn it into a structured note.",
  "author": { "name": "estebanG2003" },
  "homepage": "https://github.com/estebanG2003/video-memory",
  "license": "MIT"
}
```

`LICENSE`: copy `../Youtube Notes Bridge/LICENSE` byte for byte:
```bash
cp "../Youtube Notes Bridge/LICENSE" LICENSE
```

- [ ] **Step 3: Write the failing tests**

`tests/conftest.py`:
```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
```

`tests/test_vm_config.py`:
```python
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
```

- [ ] **Step 4: Run them and confirm they fail**

Run: TEST `tests/test_vm_config.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'vm_config'`

- [ ] **Step 5: Write `scripts/vm_config.py`**

```python
"""Config and link helpers shared by the video-memory scripts. Stdlib only."""
import json
import os
import re
import shutil
from pathlib import Path

CONFIG_PATH = Path.home() / ".video-memory" / "config.json"

_YT_ID = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")
_HOSTS = {
    "youtube": ("youtube.com", "youtu.be"),
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch"),
}


def load(path: Path | None = None) -> dict | None:
    try:
        return json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def save(cfg: dict, path: Path | None = None) -> None:
    path = Path(path or CONFIG_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(path)  # atomic: a crash mid-write can't leave half a config


def folder(cfg: dict) -> Path:
    return Path(os.environ.get("VM_FOLDER") or cfg["folder"])


def platform_of(url: str) -> str:
    host = re.sub(r"^https?://", "", url.strip(), flags=re.I).split("/")[0].lower()
    for platform, domains in _HOSTS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return platform
    raise ValueError(f"unsupported link: {url}")


def youtube_id(url: str) -> str:
    m = _YT_ID.search(url)
    if not m:
        raise ValueError(f"no YouTube video id in: {url}")
    return m.group(1)


def uv_exe() -> str:
    """uv's own installer puts it in ~/.local/bin, which a running shell may not have on PATH yet."""
    return shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv.exe")
```

- [ ] **Step 6: Run the tests and confirm they pass**

Run: TEST `tests/test_vm_config.py`
Expected: all PASS

- [ ] **Step 7: Commit**

```bash
git add .claude-plugin LICENSE scripts/vm_config.py tests docs/superpowers/specs
git commit -m "Add plugin manifest and config/link helpers"
```

---

### Task 2: YouTube transcript fetch

**Files:**
- Create: `scripts/youtube.py`, `tests/test_youtube.py`, `tests/test_live.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `youtube.Blocked(RuntimeError)`, `youtube.fetch(vid: str) -> tuple[str, str]` returning `(text, method)` with method `"browser" | "fallback" | "captions"`, `youtube.oembed(vid: str) -> tuple[str | None, str | None]` returning `(title, channel)`, `youtube.panel_params(vid: str) -> str`, `youtube.segments(data, key: str) -> list[str]`.

- [ ] **Step 1: Write the failing unit tests**

`tests/test_youtube.py`:
```python
import youtube


def test_panel_params_known_value():
    # protobuf {1189: {1: id, 3: 1}}, base64; value computed from the
    # Linux script that was tested on 2026-11-09
    assert youtube.panel_params("jNQXAC9IVRw") == "qgkPCgtqTlFYQUM5SVZSdxgB"


def test_segments_walks_nested_view_models():
    data = {"a": [{"transcriptSegmentViewModel": {"simpleText": " Hello "}},
                  {"b": {"transcriptSegmentViewModel": {"runs": [{"text": "wor"}, {"text": "ld"}]}}},
                  {"transcriptSegmentViewModel": {"simpleText": "  "}}]}
    assert youtube.segments(data, "transcriptSegmentViewModel") == ["Hello", "world"]


def test_to_prose_collapses_whitespace():
    assert youtube.to_prose(["a\nb", "  c  "]) == "a b c"
```

`tests/test_live.py`:
```python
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
```

- [ ] **Step 2: Run them and confirm they fail**

Run: TEST `tests/test_youtube.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'youtube'`

- [ ] **Step 3: Write `scripts/youtube.py`**

```python
"""YouTube transcripts through a fresh headless browser, no login.

Order (measured on Windows 2026-11-26, byte-identical output):
  1. browser:  POST /youtubei/v1/get_panel from inside the watch page (~1.5 s)
  2. fallback: click "Show transcript" and read the panel (~7 s)
  3. captions: youtube-transcript-api (often IP-blocked on servers, fine at home)
"""
import base64
import json
import re
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")

GET_PANEL_JS = """
async ([params]) => {
  const r = await fetch('/youtubei/v1/get_panel?prettyPrint=false', {
    method: 'POST',
    headers: {'content-type': 'application/json',
              'x-youtube-client-name': '1',
              'x-youtube-client-version': ytcfg.get('INNERTUBE_CLIENT_VERSION')},
    body: JSON.stringify({context: ytcfg.get('INNERTUBE_CONTEXT'),
                          panelId: 'PAmodern_transcript_view', params})});
  return [r.status, await r.text()];
}
"""

SEGMENT_JS = """
() => {
  const pick = (sel) => Array.from(document.querySelectorAll(sel))
      .map(e => e.textContent.trim()).filter(Boolean);
  let t = pick('ytd-transcript-segment-renderer .segment-text');
  if (t.length) return t;
  t = pick('transcript-segment-view-model .yt-core-attributed-string');
  if (t.length) return t;
  return pick('transcript-segment-view-model span[role="text"]');
}
"""


class Blocked(RuntimeError):
    """Google's /sorry rate-limit page. Stop; trying again soon makes it worse."""


def panel_params(vid: str) -> str:
    inner = b"\x0a\x0b" + vid.encode() + b"\x18\x01"  # {1: id, 3: 1}
    return base64.b64encode(b"\xaa\x09" + bytes([len(inner)]) + inner).decode()  # field 1189


def segments(data, key: str) -> list[str]:
    out = []

    def walk(o):
        if isinstance(o, dict):
            seg = o.get(key)
            if seg is not None:
                snip = seg.get("snippet", seg)  # old renderer nests text under "snippet"
                txt = snip.get("simpleText") or "".join(r.get("text", "") for r in snip.get("runs", []))
                if txt.strip():
                    out.append(txt.strip())
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    return out


def to_prose(segs: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(s.replace("\n", " ") for s in segs)).strip()


def _open(page, vid: str) -> None:
    page.goto(f"https://www.youtube.com/watch?v={vid}", wait_until="domcontentloaded", timeout=30000)
    if "google.com/sorry" in page.url:
        raise Blocked("YouTube is rate-limiting this connection; wait 30-40 minutes")
    for label in ("Reject all", "Accept all", "Reject the use of cookies"):
        btn = page.get_by_role("button", name=label)
        try:
            if btn.count():
                btn.first.click(timeout=2000)
                page.wait_for_load_state("domcontentloaded")
                return
        except Exception:
            pass


def _via_panel(page, vid: str) -> str:
    _open(page, vid)
    for _ in range(50):  # ~15 s; rAF-based waits stall headless
        try:
            ready = page.evaluate("() => !!(window.ytcfg && ytcfg.get && ytcfg.get('INNERTUBE_CONTEXT'))")
        except Exception:
            ready = False
        if "google.com/sorry" in page.url:
            raise Blocked("YouTube is rate-limiting this connection; wait 30-40 minutes")
        if ready:
            break
        page.wait_for_timeout(300)
    else:
        raise RuntimeError("watch page never finished loading")
    status, body = page.evaluate(GET_PANEL_JS, [panel_params(vid)])
    if status != 200:
        raise RuntimeError(f"get_panel HTTP {status}")
    return to_prose(segments(json.loads(body), "transcriptSegmentViewModel"))


def _via_click(page, vid: str) -> str:
    captured = {}

    def on_response(resp):
        if "get_transcript" in resp.url and "data" not in captured and resp.status == 200:
            try:
                captured["data"] = resp.json()
            except Exception:
                pass

    page.on("response", on_response)
    try:
        _open(page, vid)
        try:
            page.locator("tp-yt-paper-button#expand, #description-inline-expander #expand").first.click(timeout=4000)
        except Exception:
            pass
        btn = page.locator("ytd-video-description-transcript-section-renderer button, "
                           "button[aria-label='Show transcript']").first
        btn.wait_for(state="attached", timeout=8000)
        btn.scroll_into_view_if_needed(timeout=3000)
        btn.click(timeout=4000)
        deadline = time.time() + 12
        while time.time() < deadline:
            if "data" in captured:
                segs = segments(captured["data"], "transcriptSegmentRenderer")
                if segs:
                    return to_prose(segs)
            if page.evaluate(SEGMENT_JS):
                time.sleep(0.5)  # let the panel finish rendering
                return to_prose(page.evaluate(SEGMENT_JS))
            page.wait_for_timeout(300)
        raise RuntimeError("transcript panel stayed empty")
    finally:
        page.remove_listener("response", on_response)


def _via_captions(vid: str) -> str:
    from youtube_transcript_api import YouTubeTranscriptApi
    transcript = next(iter(YouTubeTranscriptApi().list(vid)))  # first listed language
    return to_prose([s.text for s in transcript.fetch()])


def fetch(vid: str) -> tuple[str, str]:
    from playwright.sync_api import sync_playwright

    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)  # fresh in-memory profile, never a real one
        try:
            ctx = browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1280, "height": 900})
            ctx.route(re.compile(r"\.(png|jpg|jpeg|webp|gif|woff2?)(\?|$)"), lambda r: r.abort())
            page = ctx.new_page()
            for method, fn in (("browser", _via_panel), ("fallback", _via_click)):
                try:
                    text = fn(page, vid)
                    if text:
                        return text, method
                    errors.append(f"{method}: empty")
                except Blocked:
                    raise
                except Exception as e:
                    errors.append(f"{method}: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
        finally:
            browser.close()
    try:
        text = _via_captions(vid)
        if text:
            return text, "captions"
        errors.append("captions: empty")
    except Exception as e:
        errors.append(f"captions: {type(e).__name__}")
    raise RuntimeError("no transcript (" + "; ".join(errors) + ")")


def oembed(vid: str) -> tuple[str | None, str | None]:
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(f"https://www.youtube.com/watch?v={vid}")
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            d = json.load(r)
        return d.get("title"), d.get("author_name")
    except Exception:
        return None, None
```

- [ ] **Step 4: Run the unit tests, then the live ones**

Run: TEST `tests/test_youtube.py`
Expected: 3 PASS

Run: `VM_LIVE=1` TEST `tests/test_live.py -k youtube`
Expected: 2 PASS. The long video comes back with method `browser`.

- [ ] **Step 5: Commit**

```bash
git add scripts/youtube.py tests/test_youtube.py tests/test_live.py
git commit -m "Add YouTube transcript fetch: get_panel, panel click, captions"
```

---

### Task 3: Instagram/Facebook audio + Whisper

**Files:**
- Create: `scripts/audio.py`
- Modify: `tests/test_live.py` (append)

**Interfaces:**
- Produces: `audio.Blocked(RuntimeError)`, `audio.download(url: str, workdir: str) -> tuple[Path, dict]` (audio file, yt-dlp info dict), `audio.transcribe(path: Path, want_gpu: bool) -> tuple[str, str, str]` returning `(text, language, device)` with device `"cuda" | "cpu"`.

- [ ] **Step 1: Append the failing live tests to `tests/test_live.py`**

```python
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
    assert device in ("cuda", "cpu")
```

- [ ] **Step 2: Run it and confirm it fails**

Run: `VM_LIVE=1` TEST `tests/test_live.py -k reel`
Expected: FAIL, `ModuleNotFoundError: No module named 'audio'`

- [ ] **Step 3: Write `scripts/audio.py`**

```python
"""Instagram / Facebook: logged-out audio download, then faster-whisper on the GPU or CPU."""
import os
import site
from pathlib import Path

BLOCK_HINTS = ("login", "log in", "401", "403", "429", "rate-limit", "rate limit", "checkpoint")


class Blocked(RuntimeError):
    """The site refused a logged-out download. Never retry with a login."""


def download(url: str, workdir: str) -> tuple[Path, dict]:
    import yt_dlp

    opts = {"format": "ba/b", "outtmpl": str(Path(workdir) / "%(id)s.%(ext)s"),
            "quiet": True, "no_warnings": True, "noplaylist": True, "cachedir": False}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return Path(ydl.prepare_filename(info)), info
    except yt_dlp.utils.DownloadError as e:
        if any(h in str(e).lower() for h in BLOCK_HINTS):
            raise Blocked(str(e).splitlines()[0]) from e
        raise


def _add_cuda_dll_dirs() -> None:
    """pip's nvidia-cublas/cudnn put DLLs in site-packages, not on PATH; CTranslate2 needs them findable."""
    if not hasattr(os, "add_dll_directory"):
        return
    for sp in [*site.getsitepackages(), site.getusersitepackages()]:
        for lib in ("cublas", "cudnn"):
            d = Path(sp) / "nvidia" / lib / "bin"
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = f"{d}{os.pathsep}{os.environ['PATH']}"


def _load(want_gpu: bool):
    _add_cuda_dll_dirs()
    import numpy as np
    from faster_whisper import WhisperModel

    tries = ([("cuda", "float16")] if want_gpu else []) + [("cpu", "int8")]
    for device, compute_type in tries:
        try:
            model = WhisperModel("small", device=device, compute_type=compute_type)
            # missing CUDA DLLs only fail on the first decode, so prove the device here
            list(model.transcribe(np.zeros(16000, dtype=np.float32))[0])
            return model, device
        except (RuntimeError, ValueError, OSError):
            if device == "cpu":
                raise


def transcribe(path: Path, want_gpu: bool) -> tuple[str, str, str]:
    model, device = _load(want_gpu)
    segs, info = model.transcribe(str(path), vad_filter=True)
    return " ".join(s.text.strip() for s in segs).strip(), info.language, device
```

- [ ] **Step 4: Run the live tests on CPU, then on GPU**

Run: `VM_LIVE=1` TEST `tests/test_live.py -k reel`
Expected: 2 PASS, device `cpu`

Run: `VM_LIVE=1 VM_GPU=1 uv run --no-project --with pytest --with playwright --with yt-dlp --with faster-whisper --with "av<19" --with youtube-transcript-api --with "nvidia-cublas-cu12>=12,<13" --with "nvidia-cudnn-cu12>=9,<10" pytest -q tests/test_live.py -k reel`
Expected: 2 PASS. Add a temporary `print(device)` and confirm it says `cuda` on the RTX 3070 desktop, then remove the print.

- [ ] **Step 5: Commit**

```bash
git add scripts/audio.py tests/test_live.py
git commit -m "Add reel audio download and Whisper with GPU-first fallback"
```

---

### Task 4: `transcribe.py` entry point

**Files:**
- Create: `scripts/transcribe.py`, `tests/test_transcribe.py`

**Interfaces:**
- Consumes: `vm_config.*`, `youtube.fetch/oembed/Blocked`, `audio.download/transcribe/Blocked`.
- Produces: CLI `uv run --quiet --script scripts/transcribe.py <link>` following the stdout protocol in Global Constraints. Python: `render(meta: dict, text: str) -> str`, `main(argv: list[str]) -> int`, `download_with_retry(url, workdir, sleep=time.sleep) -> tuple[Path, dict]`.

- [ ] **Step 1: Write the failing tests**

`tests/test_transcribe.py`:
```python
import pytest

import audio
import transcribe
import vm_config


def test_render_header_order_and_unknowns():
    out = transcribe.render({"url": "u", "platform": "youtube", "title": "T\nx", "method": "browser"}, "hello")
    assert out == ("url: u\nplatform: youtube\ntitle: T x\nchannel: unknown\n"
                   "date_saved: unknown\nmethod: browser\nlanguage: unknown\n\nhello\n")


def test_render_empty_text_is_no_speech():
    assert transcribe.render({}, "").endswith("\n\nno speech detected\n")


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


def test_blocked_retries_once_then_raises(monkeypatch):
    calls, sleeps = [], []

    def fake_download(url, workdir):
        calls.append(url)
        raise audio.Blocked("HTTP 429")

    monkeypatch.setattr(transcribe.audio, "download", fake_download)
    with pytest.raises(audio.Blocked):
        transcribe.download_with_retry("u", "w", sleep=sleeps.append)
    assert len(calls) == 2 and sleeps == [90]
```

- [ ] **Step 2: Run them and confirm they fail**

Run: TEST `tests/test_transcribe.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'transcribe'`

- [ ] **Step 3: Write `scripts/transcribe.py`**

```python
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "playwright>=1.48",
#   "yt-dlp>=2026.10.26",
#   "faster-whisper>=1.2",
#   "av<19",  # av 19 dropped open(metadata_errors=) that faster-whisper 1.2.1 passes
#   "youtube-transcript-api>=1.2",
# ]
# ///
"""Save one video's transcript.

Usage: uv run --quiet --script transcribe.py <link>
Last line of output: SAVED/EXISTS <path>, or NOT_SET_UP / BLOCKED / UNSUPPORTED / FAILED.
Exit: 0 saved or exists, 1 failed or unsupported, 2 not set up, 3 blocked.
"""
import os
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import audio
import vm_config
import youtube

GPU_PKGS = ["nvidia-cublas-cu12>=12,<13", "nvidia-cudnn-cu12>=9,<10"]
HEADER = ("url", "platform", "title", "channel", "date_saved", "method", "language")


def render(meta: dict, text: str) -> str:
    head = "\n".join(f"{k}: {' '.join(str(meta.get(k) or 'unknown').split())}" for k in HEADER)
    return f"{head}\n\n{text or 'no speech detected'}\n"


def download_with_retry(url: str, workdir: str, sleep=time.sleep):
    try:
        return audio.download(url, workdir)
    except audio.Blocked:
        sleep(90)
        return audio.download(url, workdir)


def _save(out: Path, meta: dict, text: str) -> None:
    tmp = out.with_suffix(".tmp")
    tmp.write_text(render(meta, text), encoding="utf-8", newline="\n")
    tmp.replace(out)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 1
    url = argv[0]
    cfg = vm_config.load()
    if not cfg:
        print("NOT_SET_UP: run the video-memory setup skill first")
        return 2
    if cfg.get("gpu") and os.environ.get("VM_GPU_ENV") != "1":
        # GPU libraries are ~1 GB, so they're only pulled in on machines that have an NVIDIA card
        cmd = [vm_config.uv_exe(), "run", "--quiet", *[a for p in GPU_PKGS for a in ("--with", p)],
               "--script", str(Path(__file__).resolve()), url]
        return subprocess.run(cmd, env={**os.environ, "VM_GPU_ENV": "1"}).returncode
    try:
        platform = vm_config.platform_of(url)
    except ValueError as e:
        print(f"UNSUPPORTED: {e}. Supported: YouTube, YouTube Shorts, Instagram, Facebook")
        return 1

    folder = vm_config.folder(cfg) / "transcripts"
    folder.mkdir(parents=True, exist_ok=True)
    meta = {"url": url, "platform": platform, "date_saved": date.today().isoformat()}
    try:
        if platform == "youtube":
            vid = vm_config.youtube_id(url)
            out = folder / f"youtube-{vid}.txt"
            if out.exists():
                print(f"EXISTS: {out}")
                return 0
            text, method = youtube.fetch(vid)
            title, channel = youtube.oembed(vid)
            meta |= {"title": title, "channel": channel, "method": method}
        else:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                path, info = download_with_retry(url, tmp)
                out = folder / f"{platform}-{info['id']}.txt"
                if out.exists():
                    print(f"EXISTS: {out}")
                    return 0
                text, language, device = audio.transcribe(path, bool(cfg.get("gpu")))
            caption = (info.get("description") or "").strip().split("\n")[0]
            meta |= {"title": info.get("title") or caption, "channel": info.get("uploader") or info.get("channel"),
                     "method": f"whisper-{device}", "language": language}
    except (youtube.Blocked, audio.Blocked) as e:
        print(f"BLOCKED: {e}")
        return 3
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")
        return 1
    _save(out, meta, text)
    print(f"SAVED: {out}")
    return 0


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console is cp1252
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 4: Run the unit tests**

Run: TEST `tests/test_transcribe.py`
Expected: 6 PASS

- [ ] **Step 5: Run it end to end through uv, the way the skills will**

```bash
mkdir -p .tmp/e2e
VM_FOLDER=.tmp/e2e uv run --quiet --script scripts/transcribe.py "https://www.youtube.com/shorts/jNQXAC9IVRw"
VM_FOLDER=.tmp/e2e uv run --quiet --script scripts/transcribe.py "https://www.instagram.com/reel/DfVRSAYoFPf/"
head -8 .tmp/e2e/transcripts/*.txt
```
This needs a config to exist. If `~/.video-memory/config.json` is missing, first write `{"folder": "<abs .tmp/e2e>", "gpu": true}` with `vm_config.save`. Expected: two `SAVED:` lines, and headers showing `method: browser` and `method: whisper-cuda`, with accented characters intact when the file is opened in an editor. A second run of the same link prints `EXISTS:`.

- [ ] **Step 6: Commit**

```bash
git add scripts/transcribe.py tests/test_transcribe.py
git commit -m "Add transcribe entry point with output protocol and GPU re-run"
```

---

### Task 5: Setup check

**Files:**
- Create: `scripts/setup_check.py`

**Interfaces:**
- Consumes: `vm_config.save/uv_exe`, the `transcribe.py` CLI protocol.
- Produces: CLI `uv run --quiet --script scripts/setup_check.py --folder "<path>"`. The last line is `SETUP OK: ...` (exit 0) or `SETUP FAILED: ...` (exit 1).

- [ ] **Step 1: Write `scripts/setup_check.py`**

```python
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Set up video-memory: save the folder, detect an NVIDIA GPU, install the browser,
then prove one YouTube video and one reel end to end (in a temp folder, so the user's folder stays clean).

Usage: uv run --quiet --script setup_check.py --folder "<path>"
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import vm_config

TEST_LINKS = ["https://www.youtube.com/watch?v=jNQXAC9IVRw",
              "https://www.instagram.com/reel/DfVRSAYoFPf/"]
HERE = Path(__file__).resolve().parent


def has_nvidia() -> bool:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return False
    r = subprocess.run([smi, "-L"], capture_output=True, text=True)
    return r.returncode == 0 and "GPU" in r.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", required=True)
    folder = Path(ap.parse_args().folder).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    gpu = has_nvidia()
    vm_config.save({"folder": str(folder), "gpu": gpu})
    print(f"folder: {folder}\ngpu: {'NVIDIA found' if gpu else 'none, using the processor'}", flush=True)

    uv = vm_config.uv_exe()
    print("installing the headless browser (about 124 MB, once)...", flush=True)
    if subprocess.run([uv, "run", "--quiet", "--no-project", "--with", "playwright",
                       "playwright", "install", "chromium"]).returncode:
        print("SETUP FAILED: browser install did not finish")
        return 1

    print("testing one YouTube video and one reel (first run also downloads the speech model, ~500 MB)...", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for link in TEST_LINKS:
            r = subprocess.run([uv, "run", "--quiet", "--script", str(HERE / "transcribe.py"), link],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env={**os.environ, "VM_FOLDER": tmp})
            last = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
            if not last.startswith("SAVED: "):
                print(f"SETUP FAILED: {link} -> {last}")
                return 1
            text = Path(last[len("SAVED: "):]).read_text(encoding="utf-8")
            method = next(l for l in text.splitlines() if l.startswith("method: "))
            body = text.split("\n\n", 1)[1].strip()
            if not body or body == "no speech detected":
                print(f"SETUP FAILED: {link} saved an empty transcript")
                return 1
            print(f"ok  {link}  ({method})", flush=True)
    print(f"SETUP OK: transcripts and notes will be saved in {folder}")
    return 0


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
```

- [ ] **Step 2: Run it against a scratch folder**

```bash
uv run --quiet --script scripts/setup_check.py --folder .tmp/setup-test
cat ~/.video-memory/config.json
ls .tmp/setup-test
```
Expected: `gpu: NVIDIA found`, two `ok` lines (`method: browser`, `method: whisper-cuda`), and `SETUP OK`. The config holds the absolute folder and `"gpu": true`. `.tmp/setup-test` exists and is empty, because the test transcripts went to a temp folder.

- [ ] **Step 3: Prove the CPU path**

Edit `~/.video-memory/config.json` to `"gpu": false` and run `VM_FOLDER=.tmp/e2e uv run --quiet --script scripts/transcribe.py "https://www.facebook.com/reel/2609455262867474"` after deleting any existing `facebook-*.txt` there. Expected: `method: whisper-cpu`. Record the CPU time in the build record as `[NUMBER]`, then set `gpu` back to true.

- [ ] **Step 4: Commit**

```bash
git add scripts/setup_check.py
git commit -m "Add setup check: config, GPU detect, browser install, end-to-end test"
```

---

### Task 6: Skills and the note-writer agent

**Files:**
- Create: `skills/transcript/SKILL.md`, `skills/setup/SKILL.md`, `skills/notes/SKILL.md`, `skills/notes/references/note-rules.md`, `skills/notes/references/long-note-rules.md`, `agents/note-writer.md`

**Interfaces:**
- Consumes: the `transcribe.py` and `setup_check.py` CLI protocols, and `~/.video-memory/config.json`.
- Produces: skills `video-memory:transcript`, `video-memory:notes`, `video-memory:setup`, and agent `video-memory:note-writer`.

- [ ] **Step 1: Copy the note rules from the existing skills, dropping their frontmatter**

```bash
mkdir -p skills/notes/references
awk 'f>=2{print} /^---$/{f++}' "../Youtube Notes Bridge/skills/youtube-notes/SKILL.md" > skills/notes/references/note-rules.md
awk 'f>=2{print} /^---$/{f++}' "../Youtube Notes Bridge/skills/youtube-notes-long/SKILL.md" > skills/notes/references/long-note-rules.md
head -3 skills/notes/references/note-rules.md
```
Expected: the first line is `You are a knowledge base builder...`, with no `---` and no `name:` line.

- [ ] **Step 2: Write `skills/transcript/SKILL.md`**

```markdown
---
name: transcript
description: Save the transcript of a video link as a text file. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels. Use when the user pastes one of these links and wants the transcript or wants to "save this video/reel". For a summary note, use the notes skill instead.
---

Reply to the user in the language they write in.

1. The scripts live two folders up from this skill's base directory, in `scripts/`. Run:
   `uv run --quiet --script "<scripts>/transcribe.py" "<link>"`
   If `uv` is not found, use `%USERPROFILE%\.local\bin\uv.exe` in its place.
2. Read the last line of output:
   - `SAVED: <path>` or `EXISTS: <path>`: tell the user where the transcript is and offer to write a note from it.
   - `NOT_SET_UP`: run the setup skill, then run this step once more.
   - `BLOCKED: ...`: the site refused for now. Say so plainly and suggest trying again in about 30 minutes. Never ask for a login or password, and never try one.
   - `UNSUPPORTED: ...`: say which sites work.
   - `FAILED: ...`: show the message as it is and stop.
3. The first reel on a new computer also downloads the speech model (~500 MB). Say it may take a few minutes before running.
```

- [ ] **Step 3: Write `skills/setup/SKILL.md`**

```markdown
---
name: setup
description: Set up video-memory on this computer. Use right after the plugin is installed, when the user asks to set it up, or when the transcript or notes skill reports NOT_SET_UP.
---

Reply to the user in the language they write in. Keep each message short; the user is not technical.

1. Check `uv --version`. If it fails, install uv:
   `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
   From then on, if `uv` is still not found in this session, use `%USERPROFILE%\.local\bin\uv.exe`.
2. Ask the user one question: where to save transcripts and notes. If they keep their notes in a folder (look for one that contains many `.md` files in Documents or OneDrive), suggest a `Videos` folder inside it. Otherwise suggest `Documents\Video Memory`.
3. Run, from this skill's base directory, the script two folders up in `scripts/`:
   `uv run --quiet --script "<scripts>/setup_check.py" --folder "<chosen folder>"`
   It installs the browser, detects the graphics card and tests one YouTube video and one reel. This can take several minutes the first time.
4. If the last line is `SETUP OK`, tell the user it's ready and that they can paste any YouTube, Instagram or Facebook link. If it is `SETUP FAILED: ...`, show the message and stop.
5. Turn on updates. Run `claude plugin marketplace list`, then guide the user to `/plugin` → Marketplaces → this marketplace → enable auto-update. Fixes don't arrive without it.
```

- [ ] **Step 4: Write `agents/note-writer.md`**

```markdown
---
name: note-writer
description: Writes one structured Markdown note from one saved video transcript. Dispatched by the video-memory notes skill with the transcript path, notes folder, today's date and the rules file paths.
model: sonnet
tools: Read, Write, Bash, Grep, Glob
---

You write exactly one note from one transcript, then return only the saved note's path.

You are given: the transcript path, the notes folder, today's date, and the paths of `note-rules.md` and `long-note-rules.md`.

1. The transcript starts with a header (url, platform, title, channel, date_saved, method, language), then a blank line, then the text. Use the header for title, source URL and channel. Never ask the user anything: write `Not provided` for any value that is missing or `unknown`.
2. Count the words in the transcript body (`wc -w`). Under 40,000 words, follow `note-rules.md`. Otherwise follow `long-note-rules.md`. Where either file mentions the `youtube-notes` skill, it means `note-rules.md`. The rules say "YouTube video", but they apply the same way to reels and Facebook videos.
3. Write the note in the transcript's language.
4. Before choosing tags, read the `tags:` lines of existing notes in the notes folder (`grep -h "^tags:" <notes folder>/*.md`) and reuse matching tags.
5. Save to `<notes folder>/<date> - <title>.md`. Remove the characters `<>:"/\|?*` from the title. If that file already exists, add ` (2)`, ` (3)` and so on. Create the folder if it doesn't exist. Write it as UTF-8.
6. Return only the saved path.
```

- [ ] **Step 5: Write `skills/notes/SKILL.md`**

```markdown
---
name: notes
description: Turn a video link into a structured note (core insight, frameworks, takeaways, quotes, tags), saving the transcript too. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels. Use when the user pastes one of these links and wants notes, a summary, or wants it added to their notes.
---

Reply to the user in the language they write in.

1. Get the transcript by following the transcript skill's steps 1-3 (`../transcript/SKILL.md` from this skill's base directory). Stop if it doesn't end in `SAVED:` or `EXISTS:`.
2. Read `~/.video-memory/config.json` for `folder`. The notes folder is `<folder>/notes`.
3. Dispatch the `video-memory:note-writer` agent with: the transcript path, the notes folder, today's date (YYYY-MM-DD), and the absolute paths of `references/note-rules.md` and `references/long-note-rules.md` under this skill's base directory.
4. Tell the user the note's path and its one-line core insight (read it from the saved file). Offer to answer questions about the video using the transcript.
```

- [ ] **Step 6: Load the plugin in a real session and run all three skills**

```bash
claude --plugin-dir . -p "Use the video-memory notes skill on https://www.facebook.com/reel/2609455262867474" --permission-mode acceptEdits
```
Expected: a `SAVED:` or `EXISTS:` transcript in the configured folder, and a Spanish note in `<folder>/notes/` whose frontmatter has `status: Untriaged`, 4-8 lowercase-hyphenated tags and a bare-wikilink `channel:`. Open the note and check those three properties by eye. Then confirm the agent ran on Sonnet: the session's model line, or the subagent transcript under `~/.claude/projects/` showing a `claude-sonnet-*` model. Log the result as a `[NUMBER]` entry (wall time) in the build record.

Then move `~/.video-memory/config.json` aside, run `claude --plugin-dir . -p "Save the transcript of https://youtu.be/jNQXAC9IVRw"`, and confirm the run reaches the setup skill because it printed `NOT_SET_UP`. Put the config back.

- [ ] **Step 7: Commit**

```bash
git add skills agents
git commit -m "Add transcript, notes and setup skills and the note-writer agent"
```

---

### Task 7: README, catalog repo, GitHub install test

**Files:**
- Create: `README.md`; the new repo `../plugins/` with `.claude-plugin/marketplace.json`, `README.md`, `.gitattributes`, `.gitignore`

**Interfaces:**
- Produces: marketplace name `estebang2003-plugins`; install command `claude plugin install video-memory@estebang2003-plugins`.

- [ ] **Step 1: Write `README.md`**

````markdown
# video-memory

Paste a video link into Claude and get its transcript saved to a folder, plus a structured note if you want one. Works with YouTube videos, YouTube Shorts, Instagram reels and Facebook videos and reels.

## Install

Open Claude Code (the Code tab in the Claude desktop app) and paste:

> Install the video-memory plugin from the estebanG2003/plugins marketplace, then set it up.

Setup asks one question (where to save things), then installs what it needs and tests itself. The first time takes a few minutes.

**En español:**

> Instala el plugin video-memory del marketplace estebanG2003/plugins y luego configúralo.

## Use

- "Save the transcript of <link>": saves the transcript.
- "Make notes from <link>": saves the transcript and writes a note.
- Then ask anything about the video.

## What it does on your computer

- It downloads the video's audio while logged out. It never uses your accounts.
- Speech-to-text runs on your computer, on the graphics card if there's an NVIDIA one, otherwise on the processor.
- Everything is saved in the folder you choose. Nothing is uploaded anywhere except your conversation with Claude.

## Requirements

Windows, and Claude Code from a paid Claude plan. Setup installs [uv](https://docs.astral.sh/uv/) and a headless browser (124 MB). The speech model (~500 MB) downloads on first use.

## License

MIT
````

Run the voice scan on it, since it's human-facing:
```bash
python ../../.claude/skills/_shared/scripts/voice_scan.py README.md
```
Expected: no Tier 1 hits. Fix any that come up and re-run.

- [ ] **Step 2: Create the catalog repo**

```bash
mkdir -p ../plugins/.claude-plugin && cd ../plugins
git init -q -b main
cp ../video-memory/.gitattributes ../video-memory/.gitignore .
git config user.email "181147957+estebanG2003@users.noreply.github.com"
git config user.name estebanG2003
```

`../plugins/.claude-plugin/marketplace.json`:
```json
{
  "name": "estebang2003-plugins",
  "owner": { "name": "estebanG2003" },
  "plugins": [
    {
      "name": "video-memory",
      "description": "Save the transcript of a YouTube, Instagram or Facebook video and turn it into a structured note.",
      "source": { "source": "github", "repo": "estebanG2003/video-memory" }
    }
  ]
}
```

`../plugins/README.md`:
```markdown
# plugins

Claude Code plugins. Add this catalog once: `claude plugin marketplace add estebanG2003/plugins`

| Plugin | What it does |
|---|---|
| [video-memory](https://github.com/estebanG2003/video-memory) | Saves video transcripts (YouTube, Instagram, Facebook) and writes notes from them |
```

Run: `claude plugin validate .`
Expected: `Validation passed` (warnings are fine).

- [ ] **Step 3: STOP. Owner gate before anything goes public**

Show the owner both repos' full file lists and `git log` output. Run the public-repo privacy scrub on both: grep for the owner's real name, the names of their private folders and repos, `C:\Users` and `/workspace`. Fix any hits. Pushing (creating the two public GitHub repos and pushing to them) happens only after the owner says yes.

- [ ] **Step 4: After approval, push both repos and test the real install**

```bash
gh repo create estebanG2003/video-memory --public --source . --push      # from video-memory/
gh repo create estebanG2003/plugins --public --source . --push           # from plugins/
claude plugin marketplace add estebanG2003/plugins
claude plugin install video-memory@estebang2003-plugins
claude plugin list | grep -A3 video-memory
```
Expected: installed and enabled, read from the GitHub copy and not the local folder. Then check whether `claude plugin marketplace --help` offers an auto-update flag. If it does, put it in the setup skill's step 5 in place of the `/plugin` menu instructions, and commit.

- [ ] **Step 5: Commit the README and update the build record**

```bash
git add README.md && git commit -m "Add README with install prompt"
```
Append to `docs/build-records/2026-11-26-video-memory-v1.md`: the commits, timing numbers from Tasks 3-6 and the install result, and commit it.

---

### Task 8: Clean-install test (owner-run)

Not code. The owner runs this on a Windows user account, or the laptop, that has never had uv, the browser or the plugin.

- [ ] **Step 1:** Open the Claude desktop app → Code tab, paste the README's install prompt, and answer the folder question.
- [ ] **Step 2:** Expected: `SETUP OK` within about 10 minutes. The laptop has no NVIDIA card, so it should report `none, using the processor`.
- [ ] **Step 3:** Paste one Instagram link with "make notes from this". Expected: a note in the chosen folder.
- [ ] **Step 4:** Log PASS/FAIL against the done bar in the build record's Close section. Any failure gets a `[DIFFICULTY]` entry and a fix before the plugin is sent to its user.
