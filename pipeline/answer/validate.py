"""模型輸出驗證 V1–V6（見實作規格 7.4）。"""

from __future__ import annotations

from dataclasses import dataclass, field

from council_rag.contracts import validate_answer
from council_rag.models import SearchHit

FORMAL_DOC_TYPES = {"minutes", "bill"}
MAX_CLAIM_CHARS = 500
MAX_MISSING_ITEMS = 20


class AnswerValidationError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass
class ValidatedAnswer:
    status: str
    claims: list[dict]
    missing: list[str]
    warnings: list[str] = field(default_factory=list)


def validate(raw, evidence: list[SearchHit]) -> ValidatedAnswer:
    # V1：結構
    errors = validate_answer(raw)
    if errors:
        raise AnswerValidationError("invalid_schema", "；".join(errors))

    evidence_ids = {h.chunk_id for h in evidence}
    doc_type = {h.chunk_id: h.doc_type for h in evidence}
    status = raw["status"]
    claims = [dict(c) for c in raw["claims"]]
    missing = list(raw.get("missing") or [])
    warnings: list[str] = []

    # V2：引用 ID 必須是本次證據的子集，且不得為空
    for i, claim in enumerate(claims):
        ids = claim["citation_ids"]
        if not ids:
            raise AnswerValidationError(
                "claim_without_citation", f"claims[{i}] 沒有 citation_ids"
            )
        unknown = [cid for cid in ids if cid not in evidence_ids]
        if unknown:
            raise AnswerValidationError(
                "unknown_citation", f"claims[{i}] 引用不存在的 ID：{unknown}"
            )

    # V3：正式決議須有官方議事證據（minutes 或 bill）
    kept: list[dict] = []
    dropped = 0
    for claim in claims:
        if claim["type"] == "formal_decision" and not any(
            doc_type[cid] in FORMAL_DOC_TYPES for cid in claim["citation_ids"]
        ):
            dropped += 1
            continue
        kept.append(claim)
    if dropped:
        claims = kept
        if status == "answered":
            status = "partial"
        note = f"缺少正式議事紀錄佐證（已移除 {dropped} 項 formal_decision 主張）"
        missing.append(note)
        warnings.append(note)

    # V4：狀態一致性
    if status == "insufficient" and claims:
        raise AnswerValidationError(
            "status_inconsistent", "insufficient 不得包含 claims"
        )
    if status == "answered" and (not claims or missing):
        raise AnswerValidationError(
            "status_inconsistent", "answered 需要至少一個 claim 且 missing 為空"
        )
    if status == "partial" and not missing:
        raise AnswerValidationError(
            "status_inconsistent", "partial 必須在 missing 說明缺口"
        )

    # V5：主張文字不得含網址
    for i, claim in enumerate(claims):
        text = claim["text"]
        if "http://" in text or "https://" in text or "www." in text:
            raise AnswerValidationError("url_in_text", f"claims[{i}] 含網址")

    # V6：長度上限
    for i, claim in enumerate(claims):
        if len(claim["text"]) > MAX_CLAIM_CHARS:
            raise AnswerValidationError(
                "claim_too_long", f"claims[{i}] 超過 {MAX_CLAIM_CHARS} 字"
            )
    if len(missing) > MAX_MISSING_ITEMS:
        raise AnswerValidationError(
            "too_many_missing", f"missing 超過 {MAX_MISSING_ITEMS} 項"
        )

    return ValidatedAnswer(status=status, claims=claims, missing=missing, warnings=warnings)
