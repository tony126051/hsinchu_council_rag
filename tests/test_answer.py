import json

import pytest

from council_rag import db
from pipeline.answer.client import ModelError
from pipeline.answer.service import ask
from pipeline.answer.validate import AnswerPolicy, AnswerValidationError
from pipeline.ingest.service import ingest_manifest
from pipeline.retrieval.search import search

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
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def ctx(mini_project):
    p = mini_project
    ingest_manifest(
        p["manifest"], p["db"], root=p["root"], chunks_out=p["chunks_out"]
    )
    conn = db.connect(p["db"])
    yield conn
    conn.close()


def _hit_ids(conn, query="松林國小"):
    return [h.chunk_id for h in search(conn, "test-case", query, CASE).hits]


def _answer(status="answered", claims=None, missing=None) -> str:
    return json.dumps(
        {"status": status, "claims": claims or [], "missing": missing or []},
        ensure_ascii=False,
    )


def _claim(type_, text, ids):
    return {"type": type_, "text": text, "citation_ids": ids}


NOOP = _answer(status="insufficient", claims=[], missing=[])


def test_ask_valid(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    client = FakeClient([_answer(claims=[_claim("proposal", "議員指出步道太窄。", [m1])]), NOOP, NOOP])
    out = ask(ctx, "test-case", "松林國小", CASE, client,
             model_info={"name": "fake", "endpoint": None})
    assert out.status == "answered"
    assert out.claims[0]["citation_ids"] == [m1]
    assert out.citations[m1]["source_url"] == "https://example.org/m1.pdf"
    assert out.coverage["documents"] == 3
    assert out.model["prompt_version"] == "prompt-v6"


def test_overlong_claim_is_split(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    long_text = "第一句說明。" * 120  # 720 字
    client = FakeClient([
        _answer(claims=[_claim("proposal", long_text, [m1])]), NOOP, NOOP
    ])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert out.status == "answered"
    assert len(out.claims) > 1
    assert all(len(c["text"]) <= 500 for c in out.claims)
    assert any("過長" in w for w in out.warnings)


def test_expand_turns_keeps_citations_valid(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    client = FakeClient([
        _answer(claims=[_claim("proposal", "議員指出步道太窄。", [m1])]),
        NOOP,
        NOOP,
    ])
    out = ask(
        ctx, "test-case", "松林國小", CASE, client,
        expand_turns=True, refine=True,
    )
    assert out.status == "answered"
    assert m1 in out.citations


def test_duplicate_claims_removed(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    claim = _claim("proposal", "議員指出步道太窄。", [m1])
    client = FakeClient([_answer(claims=[claim, dict(claim)]), NOOP, NOOP])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert len(out.claims) == 1
    assert any("重複" in w for w in out.warnings)


def test_low_cjk_claim_is_retried(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    english = _answer(claims=[_claim("proposal", "The member said the sidewalk is too narrow.", [m1])])
    good = _answer(claims=[_claim("proposal", "議員指出步道太窄。", [m1])])
    client = FakeClient([english, good, NOOP, NOOP])
    out = ask(
        ctx, "test-case", "松林國小", CASE, client,
        policy=AnswerPolicy(min_cjk_ratio=0.2),
    )
    assert out.status == "answered"
    assert "違反契約" in client.calls[1][-1]["content"]


def test_refine_model_error_keeps_answer(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    good = _answer(claims=[_claim("proposal", "議員指出步道太窄。", [m1])])
    client = FakeClient([
        good,
        ModelError("model_bad_response", "refine 壞掉"),
        NOOP,
    ])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert out.status == "answered"
    assert len(out.claims) == 1
    assert len(client.calls) == 3


def test_ask_repair_then_success(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    bad = _answer(claims=[_claim("proposal", "x", ["no-such-id"])])
    good = _answer(claims=[_claim("proposal", "議員指出步道太窄。", [m1])])
    client = FakeClient([bad, good, NOOP, NOOP])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert out.status == "answered"
    assert len(client.calls) == 4  # 錯誤 → 修正 → 兩輪查證
    assert "違反契約" in client.calls[1][-1]["content"]


def test_ask_retry_exhausted(ctx):
    bad = _answer(claims=[_claim("proposal", "x", ["no-such-id"])])
    client = FakeClient([bad, bad])
    with pytest.raises(AnswerValidationError) as exc:
        ask(ctx, "test-case", "松林國小", CASE, client)
    assert exc.value.code == "unknown_citation"
    assert len(client.calls) == 2


def test_decision_without_minutes_is_dropped(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    client = FakeClient([
        _answer(claims=[_claim("formal_decision", "議會已通過。", [m1])])
    ])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert out.status == "partial"
    assert out.claims == []
    assert any("正式議事" in m for m in out.missing)
    assert out.warnings


def test_decision_with_bill_citation_kept(ctx):
    ids = _hit_ids(ctx)
    bill_id = next(i for i in ids if i.startswith("bill-"))
    client = FakeClient([
        _answer(claims=[_claim("formal_decision", "議決為辦理中。", [bill_id])]),
        NOOP,
        NOOP,
    ])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert out.status == "answered"
    assert out.claims[0]["type"] == "formal_decision"


def test_no_hits_skips_model(ctx):
    client = FakeClient([])
    out = ask(ctx, "test-case", "外星人登陸", CASE, client)
    assert out.status == "insufficient"
    assert client.calls == []
    assert out.missing == ["已收錄來源未找到相關片段"]


def test_invalid_json_twice(ctx):
    client = FakeClient(["不是 JSON", "也不是"])
    with pytest.raises(AnswerValidationError) as exc:
        ask(ctx, "test-case", "松林國小", CASE, client)
    assert exc.value.code == "invalid_json"


def test_model_error_propagates(ctx):
    client = FakeClient([ModelError("model_unavailable", "連不上")])
    with pytest.raises(ModelError):
        ask(ctx, "test-case", "松林國小", CASE, client)


def test_claims_sorted_by_time(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    m2 = next(i for i in ids if i.startswith("hsq-test-2"))
    claims = [
        _claim("agency_response", "2025 年的回應。", [m2]),
        _claim("proposal", "2024 年的提案。", [m1]),
    ]
    client = FakeClient([_answer(claims=claims), NOOP, NOOP])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert [c["text"] for c in out.claims] == ["2024 年的提案。", "2025 年的回應。"]


def test_map_reduce_extracts_facts_before_answer(ctx):
    bill_id = next(i for i in _hit_ids(ctx, "辦理中") if i.startswith("bill-"))
    main = _answer(claims=[_claim("formal_decision", "議決為辦理中。", [bill_id])])
    client = FakeClient(["議決：辦理中", main, NOOP, NOOP])
    out = ask(ctx, "test-case", "辦理中", CASE, client, map_reduce=True)
    assert out.status == "answered"
    assert "已抽取的事實" in client.calls[1][-1]["content"]
    assert f"[{bill_id}] 議決：辦理中" in client.calls[1][-1]["content"]


def test_map_reduce_skips_failed_map_call(ctx):
    bill_id = next(i for i in _hit_ids(ctx, "辦理中") if i.startswith("bill-"))
    main = _answer(claims=[_claim("formal_decision", "議決為辦理中。", [bill_id])])
    client = FakeClient([ModelError("model_unavailable", "連不上"), main, NOOP, NOOP])
    out = ask(ctx, "test-case", "辦理中", CASE, client, map_reduce=True)
    assert out.status == "answered"


def test_refine_merges_new_claims(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    m2 = next(i for i in ids if i.startswith("hsq-test-2"))
    main = _answer(claims=[_claim("proposal", "第一點。", [m1])])
    extra = _answer(
        status="partial",
        claims=[_claim("agency_response", "第二點。", [m2])],
        missing=["某缺口"],
    )
    client = FakeClient([main, extra, NOOP])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert [c["text"] for c in out.claims] == ["第一點。", "第二點。"]
    assert out.status == "partial"
    assert "某缺口" in out.missing


def test_refine_failure_keeps_original_answer(ctx):
    ids = _hit_ids(ctx)
    m1 = next(i for i in ids if i.startswith("hsq-test-1"))
    main = _answer(claims=[_claim("proposal", "第一點。", [m1])])
    bad_extra = _answer(claims=[_claim("proposal", "亂引用。", ["no-such-id"])])
    client = FakeClient([main, bad_extra, NOOP])
    out = ask(ctx, "test-case", "松林國小", CASE, client)
    assert [c["text"] for c in out.claims] == ["第一點。"]
    assert out.status == "answered"
