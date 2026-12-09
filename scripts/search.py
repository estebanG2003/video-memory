# /// script
# requires-python = ">=3.10"
# dependencies = ["pypdf>=4", "python-docx>=1.1"]
# ///
"""Search saved transcripts with SQLite FTS5 + BM25, so a question can be put to every saved video.

A copy of the library plugin's fsearch.py with its own index folder (~/.video-memory/search)
and recuts/ skipped. Keep the two in step when fixing the engine.

Usage:
  uv run --quiet --script fsearch.py setup --folder <path or name> [--folder ...]
  uv run --quiet --script fsearch.py index
  uv run --quiet --script fsearch.py search '<words>' ['<other wording>' ...] [-k 8] [--who a,b [--each]] [--per-file 2] [--text]
  uv run --quiet --script fsearch.py sources
  uv run --quiet --script fsearch.py show <result number>
  uv run --quiet --script fsearch.py open <result number>

Folder names documents, desktop and downloads resolve to the real folders (OneDrive included).
Last line of output: SETUP OK / SETUP PARTIAL / SETUP FAILED, INDEX DONE / INDEX PARTIAL,
RESULTS: n / NO_MATCH / NOT_SET_UP, SOURCES: n, OPENED, or FAILED.

Each file can carry who said it, a title and a link: from a `key: value` header block (the
video-memory plugin's transcripts), from Markdown front matter (title / channel / source), or
from a `file-search-sources.json` in its folder ({"<file name or stem>": {"who", "title", "url"}}).
"""
import argparse
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
from contextlib import closing
from pathlib import Path

HOME = Path(os.environ.get("FSEARCH_HOME") or Path.home() / ".video-memory" / "search")
SCHEMA = 4  # bump when the tables change; an index with another version is rebuilt
CONTENT_EXT = {".md", ".txt", ".csv", ".json", ".html", ".htm", ".xml", ".log",
               ".py", ".js", ".ts", ".pdf", ".docx"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "AppData",
             "$Recycle.Bin", "System Volume Information",
             "recuts"}  # channel --skip-recuts parks re-uploads here: duplicates, not new material
MAX_BYTES = 20 * 1024 * 1024
# OneDrive/Dropbox placeholders: reading one downloads it, so they get a filename row only
CLOUD_ONLY_ATTRS = 0x400000 | 0x40000 | 0x1000  # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE
# `open` hands files to their default app; for these that means running code
NEVER_OPEN = {".exe", ".com", ".bat", ".cmd", ".msi", ".msp", ".ps1", ".psm1", ".vbs", ".vbe",
              ".js", ".jse", ".wsf", ".wsh", ".hta", ".scr", ".pif", ".lnk", ".url", ".reg",
              ".cpl", ".jar", ".app", ".command", ".sh"}
WINDOW = 300          # words per chunk
COMMIT_EVERY = 200    # files; an interrupted index keeps what it already read
SETUP_BUDGET = 90.0   # seconds per run, under the 2-minute tool timeout
SEARCH_BUDGET = 20.0
TOKEN = re.compile(r"[^\W_]+")  # matches FTS5 unicode61, which splits on "_"
SOURCES_FILE = "file-search-sources.json"
META_KEYS = {"title": "title", "channel": "who", "speaker": "who", "author": "who",
             "url": "url", "source": "url"}
KNOWN_FOLDERS = {"documents": "Personal", "desktop": "Desktop",
                 "downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}


def config_path() -> Path:
    return HOME / "config.json"


def load_config() -> dict | None:
    try:
        cfg = json.loads(config_path().read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) and cfg.get("folders") else None
    except (OSError, ValueError):
        return None


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def resolve_folder(arg: str) -> Path:
    """'documents' -> the real Documents folder, wherever OneDrive moved it."""
    name = arg.strip().lower()
    if name in KNOWN_FOLDERS:
        if sys.platform == "win32":
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                    return Path(os.path.expandvars(winreg.QueryValueEx(k, KNOWN_FOLDERS[name])[0]))
            except OSError:
                pass
        return Path.home() / name.capitalize()
    return Path(arg).expanduser().resolve()


# --- reading files -----------------------------------------------------------

def is_cloud_only(st: os.stat_result) -> bool:
    return bool(getattr(st, "st_file_attributes", 0) & CLOUD_ONLY_ATTRS)


def name_text(path: Path, root: Path) -> str:
    """'MATH 101/Lecture02-Intro_ML.pdf' -> 'MATH 101 Lecture 02 Intro ML pdf'."""
    try:
        rel = path.relative_to(root)
    except ValueError:
        rel = Path(path.name)
    s = re.sub(r"[_\-.]+", " ", " ".join(rel.parts))
    return re.sub(r"(?<=[^\W\d])(?=\d)|(?<=\d)(?=[^\W\d])", " ", s)


def windows(text: str, first_line: int = 1) -> list[tuple[str, str]]:
    """~WINDOW-word chunks, each labelled with the line it starts on. A line longer than a window
    (a transcript is often one line) is split by words: '<line>', '<line>#2', '<line>#3'..."""
    out, buf, start, count = [], [], first_line, 0
    for i, line in enumerate(text.splitlines(), first_line):
        words = line.split()
        if len(words) > WINDOW:
            if any(l.strip() for l in buf):
                out.append((str(start), "\n".join(buf)))
            buf, count = [], 0
            for n in range(0, len(words), WINDOW):
                out.append((f"{i}#{n // WINDOW + 1}" if n else str(i), " ".join(words[n:n + WINDOW])))
            continue
        if not buf:
            start = i
        buf.append(line)
        count += len(line.split())
        if count >= WINDOW:
            out.append((str(start), "\n".join(buf)))
            buf, count = [], 0
    if any(l.strip() for l in buf):
        out.append((str(start), "\n".join(buf)))
    return out


def md_chunks(text: str) -> list[tuple[str, str]]:
    """Split at Markdown headings; long sections are windowed further."""
    out, section, start = [], [], 1
    for i, line in enumerate(text.splitlines(), 1):
        if line.startswith("#") and section:
            out += windows("\n".join(section), start)
            section, start = [], i
        section.append(line)
    if section:
        out += windows("\n".join(section), start)
    return out


def read_text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\x00" in data[:4096]:
        return None  # binary despite its extension
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def pdf_chunks(path: Path) -> list[tuple[str, str]]:
    from pypdf import PdfReader
    out = []
    for n, page in enumerate(PdfReader(str(path)).pages, 1):
        text = page.extract_text() or ""
        if text.strip():
            out.append((f"p{n}", text))
    return out


def docx_chunks(path: Path) -> list[tuple[str, str]]:
    import docx
    lines = []
    for p in docx.Document(str(path)).paragraphs:
        style = (p.style.name or "") if p.style is not None else ""
        lines.append(("# " if style.startswith("Heading") else "") + p.text)
    return md_chunks("\n".join(lines))


def extract(path: Path) -> list[tuple[str, str]] | None:
    """(location, text) chunks; [] for a file with no text; None when reading failed."""
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            return pdf_chunks(path)
        if ext == ".docx":
            return docx_chunks(path)
        text = read_text(path)
        if text is None:
            return []
        if ext in (".html", ".htm"):
            return windows(html.unescape(re.sub(r"<[^>]+>", " ", text)))
        return md_chunks(text) if ext == ".md" else windows(text)
    except Exception:
        return None  # locked, half-synced or damaged: retried on the next run


def meta_of(text: str) -> dict:
    """who / title / url from a leading 'key: value' block or YAML front matter."""
    lines = text.splitlines()[:40]
    if lines and lines[0].strip() == "---":
        lines = lines[1:]
    out: dict = {}
    for line in lines:
        if not line.strip() or line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        field = META_KEYS.get(key.strip().lower())
        if not sep or not field or field in out:
            continue
        value = re.sub(r"\[\[([^\]|]*)(\|[^\]]*)?\]\]", r"\1", value.strip().strip("\"'"))  # [[Name]] -> Name
        if value.strip() and value.strip().lower() != "unknown":
            out[field] = value.strip()
    return out


def sidecar(folder: Path, cache: dict) -> dict:
    if folder not in cache:
        try:
            data = json.loads((folder / SOURCES_FILE).read_text(encoding="utf-8"))
            cache[folder] = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            cache[folder] = {}
    return cache[folder]


# --- index -------------------------------------------------------------------

def _open_db() -> sqlite3.Connection:
    con = sqlite3.connect(HOME / "index.db")
    try:
        if con.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
            con.execute("DROP TABLE IF EXISTS files")
            con.execute("DROP TABLE IF EXISTS chunks")
            con.execute(f"PRAGMA user_version = {SCHEMA}")
        con.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime REAL, size INTEGER, "
                    "who TEXT, whokey TEXT, title TEXT, url TEXT)")
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5("
                    "path UNINDEXED, loc UNINDEXED, name, body, tokenize='unicode61 remove_diacritics 2')")
        con.execute("SELECT count(*) FROM files").fetchone()  # surfaces corruption here
    except sqlite3.DatabaseError:
        con.close()  # Windows won't delete a file that's still open
        raise
    return con


def connect() -> sqlite3.Connection:
    """The index is only a cache: a corrupt or unreadable one is deleted and rebuilt."""
    HOME.mkdir(parents=True, exist_ok=True)
    try:
        return _open_db()
    except sqlite3.DatabaseError:
        for suffix in ("", "-journal", "-wal", "-shm"):
            (HOME / f"index.db{suffix}").unlink(missing_ok=True)
        return _open_db()


def walk(folders: list[Path]):
    seen = set()
    for root in folders:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for f in filenames:
                if f.startswith("~$") or f.startswith("."):
                    continue  # Office lock files, hidden files
                p = Path(dirpath) / f
                if p in seen:
                    continue  # overlapping folders in the config
                seen.add(p)
                try:
                    yield root, p, p.stat()
                except OSError:
                    continue


def under(path: str, roots: list[Path]) -> bool:
    return any(Path(path).is_relative_to(r) for r in roots)


def update(con: sqlite3.Connection, folders: list[Path], budget: float | None = None) -> bool:
    """Re-read changed files, drop vanished ones. Returns False if the time budget ran out
    first; what was read is committed, so the next run carries on from there."""
    deadline = None if budget is None else time.monotonic() + budget
    known = {p: (m, s) for p, m, s in con.execute("SELECT path, mtime, size FROM files")}
    entries = list(walk(folders))
    # a changed sources file relabels every file next to it
    relabel = {p.parent for _, p, st in entries
               if p.name == SOURCES_FILE and known.get(str(p)) != (st.st_mtime, st.st_size)}
    seen, pending, sources = set(), 0, {}
    for root, p, st in entries:
        key = str(p)
        seen.add(key)
        if known.get(key) == (st.st_mtime, st.st_size) and p.parent not in relabel:
            continue
        if deadline is not None and time.monotonic() > deadline:
            con.commit()
            return False
        rows: list | None = []
        if (p.suffix.lower() in CONTENT_EXT and st.st_size <= MAX_BYTES and not is_cloud_only(st)
                and p.name != SOURCES_FILE):
            rows = extract(p)
        side = sidecar(p.parent, sources)
        listed = side.get(p.name) or side.get(p.stem)
        meta = {**(meta_of(rows[0][1]) if rows else {}), **(listed if isinstance(listed, dict) else {})}
        who, title, url = (str(meta.get(f) or "") for f in ("who", "title", "url"))
        name = " ".join(filter(None, (name_text(p, root), title, who)))
        con.execute("DELETE FROM chunks WHERE path = ?", (key,))
        con.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)",
                        [(key, loc, name, body) for loc, body in rows or [("1", "")]])
        # a failed read is stored with mtime -1, so the next run tries it again
        con.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, -1.0 if rows is None else st.st_mtime, st.st_size, who, fold(who), title, url))
        pending += 1
        if pending >= COMMIT_EVERY:
            con.commit()
            pending = 0
    # drop only files under folders that were actually walked: an unplugged drive keeps its rows
    for key in [k for k in known if k not in seen and under(k, folders)]:
        con.execute("DELETE FROM chunks WHERE path = ?", (key,))
        con.execute("DELETE FROM files WHERE path = ?", (key,))
    con.commit()
    return True


def fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


# question words that match nearly every passage; a query made only of them keeps them
STOP = set("the and or of to in on for is are was be it this that with by as at from do does did "
           "my me we you he his her how what which who when where why should would could can "
           "your our an about el la los las de del que en un una por para con es se lo como mi "
           "y o al le su sus".split())


def terms(query: str) -> list[str]:
    words = [t for t in TOKEN.findall(fold(query)) if len(t) > 1 or t.isdigit()]
    return list(dict.fromkeys([t for t in words if t not in STOP] or words))


SEARCH_SQL = """
WITH hits AS MATERIALIZED (
  SELECT chunks.path AS path, loc, name, body, bm25(chunks, 0, 0, 3.0, 1.0) AS score,
         snippet(chunks, 3, '[', ']', ' ... ', 14) AS snip, who, title, url
  FROM chunks JOIN files ON files.path = chunks.path WHERE chunks MATCH ? {who})
SELECT path, loc, name, body, score, snip, who, title, url FROM (
  SELECT *, row_number() OVER (PARTITION BY path ORDER BY score) AS rn FROM hits)
WHERE rn <= ? ORDER BY score LIMIT ?"""


def search(con: sqlite3.Connection, query: str, k: int = 8, who: list[str] | None = None,
           per_file: int = 2) -> list[dict]:
    words = terms(query)
    names = [fold(w).strip() for w in who or [] if w.strip()]
    if not words:
        return []
    match = " OR ".join(f'"{w}"' for w in words)
    clause = ("AND (" + " OR ".join("instr(whokey, ?) > 0" for _ in names) + ")") if names else ""
    scored = []
    rows = con.execute(SEARCH_SQL.format(who=clause), (match, *names, per_file, max(200, k * 25)))
    for path, loc, name, body, score, snip, w, title, url in rows:
        present = set(TOKEN.findall(fold(name + " " + body)))
        snippet = " ".join((snip or name).split())  # filename-only rows have no body snippet
        scored.append((-sum(t in present for t in words), score, path, loc, snippet, w, title, url, body))
    # more of the user's words first, then BM25: plain BM25 lets one rare word outrank a passage
    # that matches most of the query
    return [{"path": p, "loc": loc, "matched": -m, "of": len(words), "snippet": s,
             "who": w or "", "title": t or "", "url": u or "", "body": b}
            for m, _, p, loc, s, w, t, u, b in sorted(scored)[:k]]


def search_many(con: sqlite3.Connection, queries: list[str], k: int = 8, who: list[str] | None = None,
                per_file: int = 2) -> list[dict]:
    """Several wordings of one question, merged round-robin so each wording gets its best hits in.
    Keyword search only finds the words typed; a second wording catches passages the first missed."""
    lists = [search(con, q, k, who, per_file) for q in queries]
    out, taken, count = [], set(), {}
    for rank in range(k):
        for hits in lists:
            if rank < len(hits):
                h = hits[rank]
                if (h["path"], h["loc"]) in taken or count.get(h["path"], 0) >= per_file:
                    continue
                taken.add((h["path"], h["loc"]))
                count[h["path"]] = count.get(h["path"], 0) + 1
                out.append(h)
    return out[:k]


# --- commands ----------------------------------------------------------------

def open_file(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 -- opening the user's own file is the point
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=True)
    else:
        subprocess.run(["xdg-open", path], check=True)


def run_index(label: str) -> int:
    cfg = load_config()
    if not cfg:
        print("NOT_SET_UP: run setup first")
        return 2
    with closing(connect()) as con:
        done = update(con, [Path(f) for f in cfg["folders"] if Path(f).is_dir()], SETUP_BUDGET)
        files = con.execute("SELECT count(*) FROM files").fetchone()[0]
    if done:
        print(f"{label} OK: {files} files indexed" if label == "SETUP" else f"INDEX DONE: {files} files indexed")
    else:
        print(f"{label} PARTIAL: {files} files so far; run index again to continue")
    return 0


def cmd_setup(folders: list[str]) -> int:
    paths = [resolve_folder(f) for f in folders]
    missing = [str(p) for p in paths if not p.is_dir()]
    if missing:
        print(f"SETUP FAILED: folder not found: {', '.join(missing)}")
        return 1
    save_json(config_path(), {"folders": [str(p) for p in paths]})
    print("folders: " + "; ".join(str(p) for p in paths), flush=True)
    return run_index("SETUP")


def label(h: dict) -> str:
    return " · ".join(filter(None, (h.get("who"), h.get("title"))))


def cmd_search(queries: list[str], k: int, who: list[str], per_file: int, text: bool,
               each: bool = False) -> int:
    cfg = load_config()
    if not cfg:
        print("NOT_SET_UP: run setup first")
        return 2
    folders = [Path(f) for f in cfg["folders"]]
    for f in folders:
        if not f.is_dir():
            print(f"note: folder not found, skipped: {f}")
    with closing(connect()) as con:
        if not update(con, [f for f in folders if f.is_dir()], SEARCH_BUDGET):
            print("note: still indexing new or changed files; results may be incomplete")
        names = [w.strip() for w in who if w.strip()]
        # --each: k hits per voice, so the biggest voice can't crowd out the rest
        groups = [(n, search_many(con, queries, k, [n], per_file)) for n in names] if each and names \
            else [("", search_many(con, queries, k, who, per_file))]
    hits = [h for _, g in groups for h in g]
    save_json(HOME / "last.json", [{x: h[x] for x in h if x != "body"} for h in hits])
    if not hits:
        print("NO_MATCH")
        return 0
    starts = {id(g[0]): n for n, g in groups if g and n}
    for i, h in enumerate(hits, 1):
        if id(h) in starts:
            print(f"=== {starts[id(h)]}")
        tag = f"  [{label(h)}]" if label(h) else ""
        print(f"{i}. {h['path']}:{h['loc']}  ({h['matched']}/{h['of']} terms){tag}  {h['snippet']}")
        if text:
            if h["url"]:
                print(f"   link: {h['url']}")
            print("   " + " ".join(h["body"].split()) + "\n")
    print(f"RESULTS: {len(hits)}")
    return 0


def cmd_sources() -> int:
    """Who the indexed files are from, so a question can be put to each voice in turn."""
    cfg = load_config()
    if not cfg:
        print("NOT_SET_UP: run setup first")
        return 2
    with closing(connect()) as con:
        update(con, [Path(f) for f in cfg["folders"] if Path(f).is_dir()], SEARCH_BUDGET)
        rows = con.execute("SELECT max(who), count(*) FROM files WHERE whokey != '' "
                           "GROUP BY whokey ORDER BY count(*) DESC").fetchall()
    for who, n in rows:
        print(f"{who}  ({n} files)")
    print(f"SOURCES: {len(rows)}")
    return 0


def last_hit(number: int) -> dict | None:
    if number < 1:
        return None
    try:
        hits = json.loads((HOME / "last.json").read_text(encoding="utf-8"))
        return hits[number - 1]
    except (OSError, ValueError, IndexError, KeyError, TypeError):
        return None


def cmd_show(number: int) -> int:
    """Print the stored text of a result: works for every format, PDF and Word included."""
    hit = last_hit(number)
    if not hit:
        print(f"FAILED: no result number {number}; search first")
        return 1
    with closing(connect()) as con:
        rows = con.execute("SELECT loc, body FROM chunks WHERE path = ?", (hit["path"],)).fetchall()
    locs = [loc for loc, _ in rows]
    at = locs.index(hit["loc"]) if hit["loc"] in locs else 0
    print(f"file: {hit['path']}")
    for loc, body in rows[max(0, at - 1):at + 2]:  # the passage plus one on each side
        print(f"--- {loc}\n{body}")
    print(f"SHOWN: {number}")
    return 0


def cmd_open(number: int) -> int:
    hit = last_hit(number)
    if not hit:
        print(f"FAILED: no result number {number}; search first")
        return 1
    path = Path(hit["path"])
    if not path.exists():
        print(f"FAILED: file no longer exists: {path}")
        return 1
    pathext = {e.lower() for e in os.environ.get("PATHEXT", "").split(";") if e}
    if path.suffix.lower() in NEVER_OPEN | pathext:
        print(f"FAILED: won't run programs or scripts; the file is in {path.parent}")
        return 1
    open_file(str(path))
    print(f"OPENED: {path}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--folder", action="append", required=True)
    sub.add_parser("index")
    q = sub.add_parser("search")
    q.add_argument("query", nargs="+", help="one or more wordings of the same question")
    q.add_argument("-k", type=int, default=8)
    q.add_argument("--who", default="", help="comma-separated: keep files whose speaker or channel contains one")
    q.add_argument("--per-file", type=int, default=2)
    q.add_argument("--text", action="store_true", help="print each passage in full")
    q.add_argument("--each", action="store_true", help="with several --who names: k results for each")
    sub.add_parser("sources")
    for name in ("show", "open"):
        sub.add_parser(name).add_argument("number", type=int)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        if e.code:
            print("FAILED: bad arguments (see usage above)")
        raise
    if a.cmd == "setup":
        return cmd_setup(a.folder)
    if a.cmd == "index":
        return run_index("INDEX")
    if a.cmd == "search":
        return cmd_search(a.query, min(max(a.k, 1), 50), a.who.split(","), min(max(a.per_file, 1), 5), a.text, a.each)
    if a.cmd == "sources":
        return cmd_sources()
    return cmd_show(a.number) if a.cmd == "show" else cmd_open(a.number)


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("FAILED: interrupted; what was indexed so far is kept")
        sys.exit(1)
    except Exception as e:  # non-technical users: end on a readable line, never a traceback
        print(f"FAILED: {type(e).__name__}: {(str(e).splitlines() or [''])[0]}")
        sys.exit(1)
