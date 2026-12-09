import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))


def make_pdf(text: str) -> bytes:
    """A minimal valid one-page PDF (with xref table) whose page shows `text`."""
    nl = b"\n"
    stream = f"BT /F1 18 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 144]/Contents 4 0 R"
            b"/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>stream" % len(stream) + nl + stream + nl + b"endstream",
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = bytearray(b"%PDF-1.4" + nl), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj" % i + body + b"endobj" + nl
    xref = len(out)
    out += b"xref" + nl + b"0 %d" % (len(objs) + 1) + nl + b"0000000000 65535 f " + nl
    out += b"".join(b"%010d 00000 n " % o + nl for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>" % (len(objs) + 1) + nl + b"startxref" + nl
    out += b"%d" % xref + nl + b"%%EOF" + nl
    return bytes(out)


@pytest.fixture
def fs(tmp_path, monkeypatch):
    monkeypatch.setenv("FSEARCH_HOME", str(tmp_path / "home"))
    import search as fsearch
    importlib.reload(fsearch)  # HOME is read at import
    return fsearch


@pytest.fixture
def docs(tmp_path):
    import docx
    d = tmp_path / "docs"
    (d / "School" / "MATH 101").mkdir(parents=True)
    (d / "notes.md").write_text("# Sales\nAna explica los guiones de ventas\n# Food\narepas recipe\n", encoding="utf-8")
    (d / "School" / "MATH 101" / "Lecture02-Intro.txt").write_text("gradient descent basics", encoding="utf-8")
    (d / "Family_Finances_2026.xlsx").write_bytes(b"PK\x03\x04binary")
    (d / "lease.pdf").write_bytes(make_pdf("pets allowed in the lease"))
    doc = docx.Document()
    doc.add_heading("Trip", level=1)
    doc.add_paragraph("Lisbon itinerary with flights")
    doc.save(str(d / "trip.docx"))
    (d / ".git").mkdir()
    (d / ".git" / "secret.txt").write_text("hiddenword", encoding="utf-8")
    (d / "node_modules").mkdir()
    (d / "node_modules" / "x.txt").write_text("hiddenword", encoding="utf-8")
    (d / "~$lock.docx").write_bytes(b"lock")
    return d


def run(fs, *argv):
    return fs.main(list(argv))


def setup(fs, folder, capsys=None):
    assert run(fs, "setup", "--folder", str(folder)) == 0
    if capsys:
        capsys.readouterr()


# --- pieces --------------------------------------------------------------------

def test_name_text_splits_words_and_digits(fs, tmp_path):
    p = tmp_path / "MATH 101" / "Lecture02-Intro_ML.pdf"
    assert fs.name_text(p, tmp_path) == "MATH 101 Lecture 02 Intro ML pdf"


def test_md_chunks_split_at_headings_with_line_numbers(fs):
    chunks = fs.md_chunks("# A\none\n# B\ntwo\nthree\n")
    assert [loc for loc, _ in chunks] == ["1", "3"]
    assert "two" in chunks[1][1]


def test_windows_split_long_text(fs):
    text = "\n".join(["word " * 100] * 7)  # 700 words on 7 lines
    assert [loc for loc, _ in fs.windows(text)] == ["1", "4", "7"]
    one_line = "intro " + "word " * 650  # a transcript on a single line
    chunks = fs.windows("title\n" + one_line)
    assert [loc for loc, _ in chunks] == ["1", "2", "2#2", "2#3"] and len(chunks[2][1].split()) == 300


def test_terms_fold_accents_split_underscores_keep_digits(fs):
    assert fs.terms("Explicá los GUIONES, guiones a") == ["explica", "guiones"]
    assert fs.terms("how should I do it") == ["how", "should", "do", "it"]  # all stopwords: kept
    assert fs.terms("money_tracker lecture 2") == ["money", "tracker", "lecture", "2"]


def test_extract_reports_failure_as_none(fs, tmp_path, monkeypatch):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"not a pdf")
    assert fs.extract(p) is None
    t = tmp_path / "bin.txt"
    t.write_bytes(b"\x00\x01\x02")
    assert fs.extract(t) == []  # binary: no text, not a failure


# --- setup and search -------------------------------------------------------------

def test_not_set_up(fs, capsys):
    assert run(fs, "search", "anything") == 2
    assert capsys.readouterr().out.strip().startswith("NOT_SET_UP")


def test_setup_rejects_missing_folder(fs, tmp_path, capsys):
    assert run(fs, "setup", "--folder", str(tmp_path / "nope")) == 1
    assert "SETUP FAILED" in capsys.readouterr().out


def test_finds_by_content_name_pdf_docx_and_accents(fs, docs, capsys):
    assert run(fs, "setup", "--folder", str(docs)) == 0
    assert "SETUP OK: 5 files" in capsys.readouterr().out  # .git, node_modules, ~$ skipped
    con = fs.connect()

    def top(q):
        return fs.search(con, q)[0]

    assert top("explicá guiones")["path"].endswith("notes.md") and top("explicá guiones")["loc"] == "1"
    assert top("arepas")["loc"] == "3"
    assert top("pets lease")["path"].endswith("lease.pdf") and top("pets lease")["loc"] == "p1"
    assert top("lisbon flights")["path"].endswith("trip.docx")
    assert top("finances xlsx")["path"].endswith("Family_Finances_2026.xlsx")
    assert top("math 101 lecture")["path"].endswith("Lecture02-Intro.txt")
    assert fs.search(con, "hiddenword") == []
    hit = top("guiones zebra")
    assert (hit["matched"], hit["of"]) == (1, 2)


def test_snake_case_counts_as_matched(fs, tmp_path):
    d = tmp_path / "code"
    d.mkdir()
    (d / "app.py").write_text("money_tracker = load()\n", encoding="utf-8")
    setup(fs, d)
    hit = fs.search(fs.connect(), "money tracker")[0]
    assert (hit["matched"], hit["of"]) == (2, 2)


def test_more_matched_words_beat_one_rare_word(fs, tmp_path):
    d = tmp_path / "rank"
    d.mkdir()
    (d / "rare.md").write_text("presupuesto " + "filler " * 40, encoding="utf-8")
    (d / "both.md").write_text("budget money " + "filler " * 40, encoding="utf-8")
    for i in range(20):  # make budget and money common, presupuesto rare
        (d / f"n{i}.md").write_text("budget money talk", encoding="utf-8")
    setup(fs, d)
    hits = fs.search(fs.connect(), "presupuesto budget money")
    assert hits[0]["matched"] >= 2 and not hits[0]["path"].endswith("rare.md")


def test_one_long_file_cannot_crowd_out_others(fs, tmp_path):
    d = tmp_path / "crowd"
    d.mkdir()
    (d / "manual.txt").write_text("\n".join(["lease " * 300] * 80), encoding="utf-8")
    for i in range(6):
        (d / f"other{i}.txt").write_text(f"a lease note {i}", encoding="utf-8")
    setup(fs, d)
    hits = fs.search(fs.connect(), "lease")
    assert sum(h["path"].endswith("manual.txt") for h in hits) <= 2
    assert sum("other" in h["path"] for h in hits) == 6


# --- index upkeep -----------------------------------------------------------------

def test_incremental_update(fs, docs, monkeypatch):
    setup(fs, docs)
    con = fs.connect()
    calls = []
    real = fs.extract
    monkeypatch.setattr(fs, "extract", lambda p: calls.append(p.name) or real(p))
    assert fs.update(con, [docs]) is True
    assert calls == []  # nothing changed, nothing re-read
    (docs / "notes.md").write_text("# New\nempanadas only\n", encoding="utf-8")
    (docs / "trip.docx").unlink()
    assert fs.update(con, [docs]) is True
    assert calls == ["notes.md"]
    assert fs.search(con, "guiones") == []
    assert fs.search(con, "empanadas")[0]["path"].endswith("notes.md")
    assert fs.search(con, "lisbon") == []


def test_failed_read_is_retried_next_run(fs, docs, monkeypatch):
    real = fs.extract
    monkeypatch.setattr(fs, "extract", lambda p: None if p.name == "lease.pdf" else real(p))
    setup(fs, docs)
    con = fs.connect()
    assert fs.search(con, "pets") == []
    monkeypatch.setattr(fs, "extract", real)  # the file is readable now
    fs.update(con, [docs])
    assert fs.search(con, "pets")[0]["path"].endswith("lease.pdf")


def test_time_budget_keeps_progress(fs, docs, capsys, monkeypatch):
    monkeypatch.setattr(fs, "SETUP_BUDGET", -1.0)  # out of time immediately
    assert run(fs, "setup", "--folder", str(docs)) == 0
    assert "SETUP PARTIAL" in capsys.readouterr().out
    monkeypatch.setattr(fs, "SETUP_BUDGET", 90.0)
    assert run(fs, "index") == 0
    assert "INDEX DONE: 5 files" in capsys.readouterr().out


def test_commits_in_batches(fs, tmp_path, monkeypatch):
    d = tmp_path / "many"
    d.mkdir()
    for i in range(5):
        (d / f"f{i}.txt").write_text(f"word{i}", encoding="utf-8")
    monkeypatch.setattr(fs, "COMMIT_EVERY", 2)
    commits = []
    con = fs.connect()

    class Spy:
        def __getattr__(self, name):
            return getattr(con, name)

        def commit(self):
            commits.append(1)
            con.commit()

    fs.update(Spy(), [d])
    assert len(commits) >= 3  # two batch commits plus the final one


def test_missing_folder_keeps_its_rows(fs, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    (a / "one.txt").write_text("alpha", encoding="utf-8")
    (b / "two.txt").write_text("bravo", encoding="utf-8")
    run(fs, "setup", "--folder", str(a), "--folder", str(b))
    con = fs.connect()
    fs.update(con, [a])  # b is unplugged: only a was walked
    assert fs.search(con, "bravo")[0]["path"].endswith("two.txt")


def test_cloud_only_file_gets_filename_row_only(fs, docs, monkeypatch):
    monkeypatch.setattr(fs, "is_cloud_only", lambda st: True)
    monkeypatch.setattr(fs, "extract", lambda p: pytest.fail(f"read cloud-only {p}"))
    setup(fs, docs)
    con = fs.connect()
    assert fs.search(con, "guiones") == []
    assert fs.search(con, "notes")[0]["path"].endswith("notes.md")


def test_corrupt_index_is_rebuilt(fs, docs, capsys):
    setup(fs, docs, capsys)
    for f in fs.HOME.glob("index.db*"):
        f.write_bytes(b"this is not a database" * 100)
    assert run(fs, "search", "arepas") == 0
    assert "notes.md:3" in capsys.readouterr().out


def test_schema_change_rebuilds(fs, docs, capsys):
    setup(fs, docs, capsys)
    con = sqlite3.connect(fs.HOME / "index.db")
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    assert run(fs, "search", "arepas") == 0
    assert "notes.md:3" in capsys.readouterr().out


# --- show, open, protocol ------------------------------------------------------------

def test_search_output_show_and_open(fs, docs, monkeypatch, capsys):
    setup(fs, docs, capsys)
    assert run(fs, "search", "lisbon flights") == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1].startswith("RESULTS:")
    assert out[0].startswith("1. ") and "trip.docx" in out[0] and "(2/2 terms)" in out[0]
    assert run(fs, "show", "1") == 0
    shown = capsys.readouterr().out
    assert "Lisbon itinerary with flights" in shown and shown.strip().endswith("SHOWN: 1")
    opened = []
    monkeypatch.setattr(fs, "open_file", opened.append)
    assert run(fs, "open", "1") == 0
    assert opened and opened[0].endswith("trip.docx")
    for bad in ("0", "-1", "99"):
        assert run(fs, "open", bad) == 1


def test_open_refuses_programs(fs, tmp_path, monkeypatch, capsys):
    d = tmp_path / "dl"
    d.mkdir()
    (d / "setup.exe").write_bytes(b"MZ")
    (d / "install.js").write_text("run()", encoding="utf-8")
    setup(fs, d, capsys)
    monkeypatch.setattr(fs, "open_file", lambda p: pytest.fail(f"opened {p}"))
    for q in ("setup exe", "install js"):
        run(fs, "search", q)
        capsys.readouterr()
        assert run(fs, "open", "1") == 1
        assert "won't run programs" in capsys.readouterr().out


def test_no_match(fs, docs, capsys):
    setup(fs, docs, capsys)
    assert run(fs, "search", "zzqqxx") == 0
    assert capsys.readouterr().out.strip() == "NO_MATCH"


def test_bad_arguments_end_on_protocol_line(fs, capsys):
    with pytest.raises(SystemExit):
        run(fs, "open", "abc")
    assert capsys.readouterr().out.strip().endswith("FAILED: bad arguments (see usage above)")


def test_known_folder_names_resolve(fs):
    p = fs.resolve_folder("documents")
    assert p.name.lower() == "documents"


# --- sources: who said it, several wordings ----------------------------------------------

@pytest.fixture
def talks(tmp_path):
    d = tmp_path / "talks"
    d.mkdir()
    # the video-memory plugin's transcript format
    (d / "youtube-abc.txt").write_text(
        "url: https://youtu.be/abc\nplatform: youtube\ntitle: Pricing talk\nchannel: Ana Ruiz\n\n"
        "raise your prices when demand outruns supply", encoding="utf-8")
    # a note with front matter and a wiki-link channel
    (d / "note.md").write_text(
        '---\ntitle: Hiring note\nsource: https://example.com/v\nchannel: "[[Bo Chen|Bo]]"\ntags:\n  - a\n---\n'
        "# Core\nhire slowly and fire fast, pricing comes later\n", encoding="utf-8")
    # a bare transcript labelled by the folder's sources file
    (d / "xyz.txt").write_text("charge more for pricing tiers and anchor high", encoding="utf-8")
    (d / "file-search-sources.json").write_text(
        '{"xyz": {"who": "Cy Dee", "title": "Tiers", "url": "https://youtu.be/xyz"}}', encoding="utf-8")
    return d


def test_meta_of_header_front_matter_and_unknown(fs):
    assert fs.meta_of("url: u\ntitle: T\nchannel: unknown\n\nbody") == {"url": "u", "title": "T"}
    assert fs.meta_of('---\nchannel: "[[Bo Chen|Bo]]"\ntags:\n  - x\nsource: s\n---\n# h')["who"] == "Bo Chen"
    assert fs.meta_of("what's up everyone, today: pricing") == {}


def test_results_carry_who_title_and_filter_by_who(fs, talks, capsys):
    setup(fs, talks, capsys)
    assert run(fs, "search", "pricing", "-k", "10") == 0
    out = capsys.readouterr().out
    assert "[Ana Ruiz · Pricing talk]" in out and "[Bo Chen · Hiring note]" in out and "[Cy Dee · Tiers]" in out
    assert run(fs, "search", "pricing", "--who", "ana,cy") == 0
    out = capsys.readouterr().out
    assert "youtube-abc.txt" in out and "xyz.txt" in out and "note.md" not in out
    assert run(fs, "search", "pricing", "--who", "nobody") == 0
    assert capsys.readouterr().out.strip() == "NO_MATCH"


def test_speaker_name_is_searchable(fs, talks, capsys):
    setup(fs, talks, capsys)
    run(fs, "search", "ruiz")
    assert "youtube-abc.txt" in capsys.readouterr().out


def test_several_wordings_merge_and_one_per_file(fs, talks, capsys):
    setup(fs, talks, capsys)
    assert run(fs, "search", "raise prices demand", "hire fire slowly", "--per-file", "1", "--text") == 0
    out = capsys.readouterr().out
    assert "youtube-abc.txt" in out and "note.md" in out  # each wording brought its own best hit
    assert "link: https://youtu.be/abc" in out and "raise your prices when demand" in out
    assert out.count("note.md") == 1


def test_sources_lists_voices_and_sidecar_edit_relabels(fs, talks, capsys):
    setup(fs, talks, capsys)
    assert run(fs, "sources") == 0
    out = capsys.readouterr().out
    assert "Ana Ruiz  (1 files)" in out and "Cy Dee" in out and out.strip().endswith("SOURCES: 3")
    (talks / "file-search-sources.json").write_text('{"xyz.txt": {"who": "Dee Two"}}', encoding="utf-8")
    run(fs, "search", "anchor", "--who", "dee two")
    assert "xyz.txt" in capsys.readouterr().out


def test_each_gives_every_voice_its_own_results(fs, talks, capsys):
    setup(fs, talks, capsys)
    assert run(fs, "search", "pricing", "--who", "ana,bo,cy", "--each", "-k", "1") == 0
    out = capsys.readouterr().out
    assert out.index("=== ana") < out.index("youtube-abc.txt") < out.index("=== bo") < out.index("note.md")
    assert "=== cy" in out and out.strip().endswith("RESULTS: 3")


def test_recuts_folder_is_skipped(fs, tmp_path):
    root = tmp_path / "videos"
    (root / "recuts").mkdir(parents=True)
    (root / "kept.txt").write_text("pricing ladder advice", encoding="utf-8")
    (root / "recuts" / "dupe.txt").write_text("pricing ladder advice", encoding="utf-8")
    assert fs.cmd_setup([str(root)]) == 0
    with fs.closing(fs.connect()) as con:
        paths = [p for (p,) in con.execute("SELECT path FROM files")]
    assert [Path(p).name for p in paths] == ["kept.txt"]
