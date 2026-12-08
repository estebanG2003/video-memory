"""YouTube transcripts through a fresh headless browser, no login.

Order (measured on Windows 2026-11-26, byte-identical output):
  1. browser:  POST /youtubei/v1/get_panel from inside the watch page (~1.5 s)
  2. fallback: click "Show transcript" and read the panel (~7 s)
  3. captions: youtube-transcript-api (often IP-blocked on servers, fine at home)
"""
import base64
import contextlib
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


METHODS = {"browser": _via_panel, "fallback": _via_click}


@contextlib.contextmanager
def session():
    """One fresh headless browser page; several videos can be fetched through it."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)  # fresh in-memory profile, never a real one
        try:
            ctx = browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1280, "height": 900})
            ctx.route(re.compile(r"\.(png|jpg|jpeg|webp|gif|woff2?)(\?|$)"), lambda r: r.abort())
            yield ctx.new_page()
        finally:
            browser.close()


def fetch(vid: str) -> tuple[str, str]:
    errors = []
    try:
        with session() as page:
            for method, fn in METHODS.items():
                try:
                    text = fn(page, vid)
                    if text:
                        return text, method
                    errors.append(f"{method}: empty")
                except Blocked:
                    raise
                except Exception as e:
                    errors.append(f"{method}: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
    except Blocked:
        raise
    except Exception as e:  # Chromium missing or failed to launch: the captions route may still work
        errors.append(f"browser: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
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
