import pytest

from council_rag import db
from pipeline.ingest.service import ingest_manifest
from pipeline.retrieval.diversify import diversify
from pipeline.retrieval.search import UnknownCase, search

CASE = {
    "case_id": "test-case",
    "schools": ["松林國小"],
    "locations": [],
    "case_numbers": [],
    "synonyms": {"通學步道": ["庇護步道"]},
}


@pytest.fixture
def conn(mini_project):
    p = mini_project
    ingest_manifest(
        p["manifest"], p["db"], root=p["root"], chunks_out=p["chunks_out"]
    )
    connection = db.connect(p["db"])
    yield connection
    connection.close()


def test_school_exact_match_first(conn):
    out = search(conn, "test-case", "松林國小", CASE)
    assert out.hits
    assert "松林國小" in out.hits[0].original_text


def test_cross_meeting_covered(conn):
    out = search(conn, "test-case", "松林國小 通學步道", CASE, top_k=4)
    meetings = {h.meeting_id for h in out.hits}
    assert {"hsq-test-1-20240101-am", "hsq-test-2-20250101-am"} <= meetings


def test_no_hit(conn):
    out = search(conn, "test-case", "外星人登陸", CASE)
    assert out.hits == []
    assert out.candidates == 0


def test_unknown_case(conn):
    with pytest.raises(UnknownCase):
        search(conn, "nope", "松林國小", CASE)


def test_name_query_scoped_with_school(conn):
    out = search(conn, "test-case", "王議員 質詢", CASE)
    assert any(t.text == "松林國小" for t in out.terms)


def test_query_without_name_not_scoped(conn):
    out = search(conn, "test-case", "外星人登陸", CASE)
    assert all(t.text != "松林國小" for t in out.terms)
    assert out.hits == []


def test_speaker_name_finds_chunk(conn):
    out = search(conn, "test-case", "王議員 通學步道", CASE)
    assert out.hits
    assert any(h.speaker == "王議員" for h in out.hits)


def test_bill_found_by_resolution(conn):
    out = search(conn, "test-case", "辦理中", CASE)
    assert any(h.doc_id.startswith("bill-") for h in out.hits)


def test_metadata_filters(conn):
    from council_rag.models import SearchFilters

    out = search(conn, "test-case", "松林國小", CASE, filters=SearchFilters(doc_types=("bill",)))
    assert out.hits and all(h.doc_type == "bill" for h in out.hits)

    out = search(
        conn, "test-case", "松林國小", CASE, filters=SearchFilters(date_from="2025-01-01")
    )
    assert out.hits and all(h.meeting_date == "2025-01-01" for h in out.hits)

    out = search(
        conn, "test-case", "松林國小", CASE, filters=SearchFilters(speaker="陳議員")
    )
    assert out.hits and all(h.speaker == "陳議員" for h in out.hits)


def test_diversify_caps_per_meeting():
    def row(meeting, cid):
        return {"meeting_id": meeting, "chunk_id": cid}

    scored = [
        (10, row("m1", "a"), ()),
        (9, row("m1", "b"), ()),
        (8, row("m1", "c"), ()),
        (7, row("m2", "d"), ()),
        (6, row("m2", "e"), ()),
    ]
    picked = diversify(scored, 4)
    assert len(picked) == 4
    counts: dict[str, int] = {}
    for _, r, _ in picked:
        counts[r["meeting_id"]] = counts.get(r["meeting_id"], 0) + 1
    assert counts == {"m1": 2, "m2": 2}


def test_diversify_single_meeting_no_cap():
    scored = [
        (10 - i, {"meeting_id": "m1", "chunk_id": str(i)}, ()) for i in range(5)
    ]
    assert len(diversify(scored, 4)) == 4
