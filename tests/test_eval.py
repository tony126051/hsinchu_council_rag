import json
from pathlib import Path

import pytest

from council_rag import db
from eval.metrics import decision_without_minutes, forbidden_hits, retrieval_hit
from eval.runner import EvalError, load_questions, run_eval
from pipeline.ingest.service import ingest_manifest

CASE = {
    "case_id": "test-case",
    "schools": ["松林國小"],
    "locations": [],
    "case_numbers": [],
    "synonyms": {"通學步道": ["庇護步道"]},
}


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def complete(self, messages):
        self.calls += 1
        return self.responses.pop(0)


@pytest.fixture
def ctx(mini_project):
    p = mini_project
    ingest_manifest(
        p["manifest"], p["db"], root=p["root"], chunks_out=p["chunks_out"]
    )
    conn = db.connect(p["db"])
    yield conn
    conn.close()


def _questions(conn) -> list[dict]:
    cid = conn.execute(
        "SELECT chunk_id FROM chunks WHERE doc_id LIKE 'hsq-test-1%' "
        "ORDER BY chunk_id LIMIT 1"
    ).fetchone()["chunk_id"]
    return [
        {"question_id": "T1", "case_id": "test-case", "question": "松林國小 通學步道",
         "expected_status": "answered", "expected_facts": ["測試"],
         "gold_evidence_sets": [[cid]], "forbidden_claims": []},
        {"question_id": "T2", "case_id": "test-case", "question": "外星人登陸",
         "expected_status": "insufficient", "expected_facts": [],
         "gold_evidence_sets": [], "forbidden_claims": ["已登陸"]},
    ]


def test_retrieval_hit():
    assert retrieval_hit([["a", "b"]], ["a", "b", "c"]) == (True, [])
    assert retrieval_hit([["a", "b"], ["c"]], ["c", "x"]) == (True, [])
    hit, missing = retrieval_hit([["a", "b"]], ["a", "x"])
    assert hit is False
    assert missing == ["b"]


def test_forbidden_hits():
    assert forbidden_hits(["已設置紅綠燈"], ["已設置", "照案通過"]) == ["已設置"]
    assert forbidden_hits(["別的"], ["已設置"]) == []


def test_decision_without_minutes():
    claims = [{"type": "formal_decision", "citation_ids": ["a"]}]
    assert decision_without_minutes(claims, {"a": {"doc_type": "transcript"}}) == 1
    assert decision_without_minutes(claims, {"a": {"doc_type": "bill"}}) == 0
    assert decision_without_minutes(claims, {"a": {"doc_type": "minutes"}}) == 0


def test_load_questions_rejects_bad_line(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text('{"question_id": "x"}\n', encoding="utf-8")
    with pytest.raises(EvalError):
        load_questions(path)


def test_run_eval_retrieval(ctx, tmp_path):
    qs = _questions(ctx)
    report = run_eval(
        ctx, "test-case", CASE, qs, mode="retrieval", out_dir=tmp_path / "reports"
    )
    assert report["summary"]["retrieval"]["hits"] == 1
    assert report["summary"]["composition"] == {
        "single_meeting": 1, "cross_meeting": 0, "insufficient": 1,
    }
    assert Path(report["report_files"]["json"]).is_file()
    assert Path(report["report_files"]["md"]).is_file()


def test_run_eval_full_with_fake_model(ctx, tmp_path):
    qs = _questions(ctx)
    cid = qs[0]["gold_evidence_sets"][0][0]
    answer = json.dumps(
        {"status": "answered",
         "claims": [{"type": "proposal", "text": "議員指出步道問題。", "citation_ids": [cid]}],
         "missing": []},
        ensure_ascii=False,
    )
    noop = json.dumps(
        {"status": "insufficient", "claims": [], "missing": []}, ensure_ascii=False
    )
    client = FakeClient([answer, noop, noop])
    report = run_eval(
        ctx, "test-case", CASE, qs, mode="full", client=client,
        model_info={"name": "fake", "endpoint": None}, out_dir=tmp_path / "reports",
    )
    assert client.calls == 3  # T1：回答＋兩輪查證；T2 無命中，不呼叫模型
    assert report["summary"]["refusal"]["pass"] is True
    assert report["summary"]["invalid_citations"] == 0
    assert report["questions"][0]["auto"]["status"] == "answered"
    assert report["config"]["prompt_version"] == "prompt-v6"


def test_run_eval_full_records_error_and_continues(ctx, tmp_path):
    qs = _questions(ctx)
    client = FakeClient(["不是 JSON", "也不是"])
    report = run_eval(
        ctx, "test-case", CASE, qs, mode="full", client=client,
        model_info={"name": "fake", "endpoint": None}, out_dir=tmp_path / "reports",
    )
    assert report["questions"][0]["auto"]["status"] == "error"
    assert report["questions"][1]["auto"]["status"] == "insufficient"
    assert report["summary"]["refusal"]["pass"] is True


def test_run_eval_rejects_mixed_cases(ctx, tmp_path):
    qs = _questions(ctx)
    qs[1]["case_id"] = "other-case"
    with pytest.raises(EvalError):
        run_eval(ctx, "test-case", CASE, qs, mode="retrieval", out_dir=tmp_path)


def test_run_eval_rejects_unknown_gold_id(ctx, tmp_path):
    qs = _questions(ctx)
    qs[0]["gold_evidence_sets"] = [["no-such-chunk"]]
    with pytest.raises(EvalError):
        run_eval(ctx, "test-case", CASE, qs, mode="retrieval", out_dir=tmp_path)
