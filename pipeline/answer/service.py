"""ask 流程：檢索 → 提示 → 模型 → 驗證 → 補引用 → 結構化輸出。"""

from __future__ import annotations

import json

from council_rag import db
from council_rag.text import normalize
from pipeline.answer.client import ModelError
from pipeline.answer.prompt import (
    DEFAULT_PROMPTS,
    PromptPack,
    build_map_messages,
    build_messages,
    build_refine_messages,
    build_refine_subq_messages,
)
from pipeline.answer.render import AnswerOutput
from pipeline.answer.validate import (
    DEFAULT_POLICY,
    AnswerPolicy,
    AnswerValidationError,
    validate,
)
from pipeline.retrieval.search import expand_hits_to_turns, search


def coverage_for_case(conn, case_id: str) -> dict:
    docs = db.case_documents(conn, case_id)
    dates = sorted(d["meeting_date"] for d in docs if d["meeting_date"])
    return {
        "documents": len(docs),
        "date_min": dates[0] if dates else None,
        "date_max": dates[-1] if dates else None,
    }


def _parse_json(text: str) -> dict:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnswerValidationError("invalid_json", f"不是合法 JSON：{exc}") from exc
    if not isinstance(raw, dict):
        raise AnswerValidationError("invalid_json", "輸出必須是 JSON 物件")
    return raw


MAX_MAP_FACTS = 40


def _map_facts(client, question: str, hits, prompts: PromptPack) -> list[tuple[str, str]]:
    """逐筆證據抽取事實（map）；單筆失敗只跳過該筆。"""
    facts: list[tuple[str, str]] = []
    for hit in hits:
        try:
            raw = client.complete(build_map_messages(question, hit, prompts))
        except ModelError:
            continue
        for line in raw.splitlines():
            line = line.strip().lstrip("-•* ").strip()
            if not line or "無關" in line:
                continue
            facts.append((hit.chunk_id, line[:200]))
    return facts[:MAX_MAP_FACTS]


def _merge_extra(validated, extra) -> None:
    seen = {normalize(c["text"]) for c in validated.claims}
    for claim in extra.claims:
        key = normalize(claim["text"])
        if key not in seen:
            validated.claims.append(claim)
            seen.add(key)
    for item in extra.missing:
        if item not in validated.missing:
            validated.missing.append(item)
    if validated.status == "answered" and validated.missing:
        validated.status = "partial"


def _one_refine(client, messages, hits, validated, policy: AnswerPolicy) -> None:
    try:
        extra = validate(_parse_json(client.complete(messages)), hits, policy)
    except (AnswerValidationError, ModelError):
        return
    if extra.claims:
        _merge_extra(validated, extra)


def _refine(
    client,
    question: str,
    hits,
    validated,
    prompts: PromptPack,
    policy: AnswerPolicy,
) -> None:
    """第二輪查證：先補一般遺漏，再依子問逐項檢查（就地修改 validated）。

    失敗（無效輸出、模型錯誤）時保留原答案，不讓 refine 把整個 ask 變成錯誤。
    """
    if not validated.claims:
        return

    def current() -> dict:
        return {
            "status": validated.status,
            "claims": validated.claims,
            "missing": validated.missing,
        }

    _one_refine(
        client,
        build_refine_messages(question, hits, current(), prompts),
        hits,
        validated,
        policy,
    )
    _one_refine(
        client,
        build_refine_subq_messages(question, hits, current(), prompts),
        hits,
        validated,
        policy,
    )


def ask(
    conn,
    case_id: str,
    question: str,
    case: dict,
    client,
    top_k: int = 8,
    model_info: dict | None = None,
    refine: bool = True,
    map_reduce: bool = False,
    prompts: PromptPack | None = None,
    policy: AnswerPolicy | None = None,
    filters=None,
    expand_turns: bool = False,
) -> AnswerOutput:
    prompts = prompts or DEFAULT_PROMPTS
    policy = policy or DEFAULT_POLICY
    search_out = search(conn, case_id, question, case, top_k, filters)
    evidence_hits = (
        expand_hits_to_turns(conn, search_out.hits)
        if expand_turns
        else search_out.hits
    )
    coverage = coverage_for_case(conn, case_id)
    model = dict(model_info or {"name": type(client).__name__, "endpoint": None})
    model.setdefault("prompt_version", prompts.version)

    if not search_out.hits:
        return AnswerOutput(
            question=question,
            case_id=case_id,
            status="insufficient",
            claims=[],
            citations={},
            coverage=coverage,
            missing=["已收錄來源未找到相關片段"],
            model=model,
        )

    extracted = (
        _map_facts(client, question, evidence_hits, prompts) if map_reduce else None
    )
    messages = build_messages(question, evidence_hits, extracted, prompts)
    validated = None
    for attempt in (1, 2):
        raw_text = client.complete(messages)
        try:
            validated = validate(_parse_json(raw_text), evidence_hits, policy)
            break
        except AnswerValidationError as exc:
            if attempt == 2:
                raise
            messages = messages + [
                {"role": "assistant", "content": raw_text[:4000]},
                {"role": "user", "content": f"你的輸出違反契約：{exc}。請修正並只輸出 JSON。"},
            ]
    assert validated is not None
    if refine:
        _refine(client, question, evidence_hits, validated, prompts, policy)

    rows = db.chunks_by_ids(
        conn,
        sorted({cid for c in validated.claims for cid in c["citation_ids"]}),
    )
    citations = {
        cid: {
            "doc_id": row["doc_id"],
            "meeting_id": row["meeting_id"],
            "meeting_date": row["meeting_date"],
            "speaker": row["speaker"],
            "doc_type": row["doc_type"],
            "source_url": row["source_url"],
            "source_page": row["source_page"],
            "printed_page": row["printed_page"],
            "excerpt": row["original_text"],
        }
        for cid, row in rows.items()
    }

    def first_date(claim: dict) -> str:
        dates = [
            rows[cid]["meeting_date"]
            for cid in claim["citation_ids"]
            if cid in rows and rows[cid]["meeting_date"]
        ]
        return min(dates) if dates else "9999-99-99"

    ordered = sorted(enumerate(validated.claims), key=lambda pair: (first_date(pair[1]), pair[0]))
    claims = [claim for _, claim in ordered]

    return AnswerOutput(
        question=question,
        case_id=case_id,
        status=validated.status,
        claims=claims,
        citations=citations,
        coverage=coverage,
        missing=validated.missing,
        model=model,
        warnings=validated.warnings,
    )
