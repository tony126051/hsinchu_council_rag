import hashlib
import json

from council_rag import db
from council_rag.contracts import CHUNK_FIELDS
from pipeline.ingest.service import ingest_manifest


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ingest(p, **kwargs):
    return ingest_manifest(
        p["manifest"], p["db"], root=p["root"], chunks_out=p["chunks_out"], **kwargs
    )


def test_ingest_then_idempotent(mini_project):
    p = mini_project
    s1 = _ingest(p)
    assert (s1.ingested, s1.failed, s1.chunks_inserted) == (3, 0, 6)
    h1 = _sha(p["chunks_out"])

    s2 = _ingest(p)
    assert (s2.skipped, s2.chunks_inserted) == (3, 0)
    assert _sha(p["chunks_out"]) == h1


def test_chunks_jsonl_contract(mini_project):
    p = mini_project
    _ingest(p)
    lines = p["chunks_out"].read_text(encoding="utf-8").splitlines()
    assert len(lines) == 6
    for line in lines:
        assert set(json.loads(line)) == set(CHUNK_FIELDS)


def test_bad_sha_fails_one_doc(mini_project):
    p = mini_project
    (p["root"] / "data" / "raw" / "m1.jsonl").write_text("壞掉\n", encoding="utf-8")
    s = _ingest(p)
    assert (s.failed, s.ingested) == (1, 2)
    assert any("sha256" in e["message"] for e in s.errors)


def test_dry_run_writes_no_chunks(mini_project):
    p = mini_project
    s = _ingest(p, dry_run=True)
    assert s.ingested == 3
    assert not p["chunks_out"].exists()
    conn = db.connect(p["db"])
    try:
        assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
    finally:
        conn.close()


def test_manifest_missing_file(mini_project):
    p = mini_project
    p["manifest"].unlink()
    try:
        _ingest(p)
    except Exception as exc:  # ContractError
        assert "manifest" in str(exc)
    else:
        raise AssertionError("應該要失敗")
