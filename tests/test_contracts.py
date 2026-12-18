from council_rag.contracts import (
    validate_answer,
    validate_chunk_record,
    validate_manifest,
)


def valid_doc() -> dict:
    return {
        "doc_id": "d1",
        "meeting_id": "m1",
        "meeting_date": "2024-01-01",
        "title": "t",
        "doc_type": "transcript",
        "source_url": "https://example.org/x",
        "retrieved_at": "2024-01-02T00:00:00+08:00",
        "source_revision": "r1",
        "sha256": "a" * 64,
        "attribution": "測試",
        "raw_file": "data/raw/x.jsonl",
    }


def valid_manifest() -> dict:
    return {
        "manifest_version": 1,
        "case_id": "c",
        "case_name": "n",
        "documents": [valid_doc()],
    }


def test_valid_manifest():
    assert validate_manifest(valid_manifest()) == []


def test_missing_doc_key():
    m = valid_manifest()
    del m["documents"][0]["sha256"]
    assert any("sha256" in e for e in validate_manifest(m))


def test_bad_sha():
    m = valid_manifest()
    m["documents"][0]["sha256"] = "xyz"
    assert any("sha256" in e for e in validate_manifest(m))


def test_duplicate_doc_id():
    m = valid_manifest()
    m["documents"].append(valid_doc())
    assert any("重複" in e for e in validate_manifest(m))


def test_bad_doc_type():
    m = valid_manifest()
    m["documents"][0]["doc_type"] = "video"
    assert any("doc_type" in e for e in validate_manifest(m))


def test_empty_documents():
    m = valid_manifest()
    m["documents"] = []
    assert any("documents" in e for e in validate_manifest(m))


CHUNK = {
    "chunk_id": "c1", "doc_id": "d1", "meeting_id": "m",
    "meeting_date": "2024-01-01", "speaker": "s", "turn_start": 0,
    "turn_end": 0, "source_page": None, "printed_page": None,
    "original_text": "原文", "search_text": "原文",
}


def test_chunk_ok():
    assert validate_chunk_record(dict(CHUNK)) == []


def test_chunk_missing_field():
    c = dict(CHUNK)
    del c["search_text"]
    assert any("search_text" in e for e in validate_chunk_record(c))


def test_chunk_extra_field():
    c = dict(CHUNK, extra="x")
    assert any("extra" in e for e in validate_chunk_record(c))


def test_answer_ok():
    raw = {
        "status": "answered",
        "claims": [{"type": "proposal", "text": "有提案", "citation_ids": ["c1"]}],
        "missing": [],
    }
    assert validate_answer(raw) == []


def test_answer_bad_status():
    raw = {"status": "done", "claims": [], "missing": []}
    assert any("status" in e for e in validate_answer(raw))


def test_answer_bad_claim_type():
    raw = {"status": "answered", "claims": [
        {"type": "decision", "text": "x", "citation_ids": ["c1"]}]}
    assert any("type" in e for e in validate_answer(raw))


def test_answer_bad_citation_ids():
    raw = {"status": "answered", "claims": [
        {"type": "proposal", "text": "x", "citation_ids": "c1"}]}
    assert any("citation_ids" in e for e in validate_answer(raw))
