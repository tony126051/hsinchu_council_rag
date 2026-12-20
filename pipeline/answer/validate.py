"""模型輸出驗證 V1–V6（見實作規格 7.4）。"""

from __future__ import annotations

from dataclasses import dataclass, field

from council_rag.contracts import CLAIM_TYPES, validate_answer
from council_rag.models import SearchHit
from council_rag.text import normalize

FORMAL_DOC_TYPES = frozenset({"minutes", "bill"})
MAX_CLAIM_CHARS = 500
MAX_MISSING_ITEMS = 20


@dataclass(frozen=True)
class AnswerPolicy:
    """答案驗證政策：Domain Pack 可改主張類型與正式決議的認定方式。"""

    claim_types: tuple[str, ...] = tuple(sorted(CLAIM_TYPES))
    formal_claim_type: str = "formal_decision"
    formal_doc_types: frozenset[str] = FORMAL_DOC_TYPES
    min_cjk_ratio: float = 0.0


DEFAULT_POLICY = AnswerPolicy()


def _cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    cjk = sum(1 for ch in text if "\u3400" <= ch <= "\u9fff")
    return cjk / len(text)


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


def _split_long_claim(text: str, limit: int = MAX_CLAIM_CHARS) -> list[str]:
    """依句號／分號／逗號把過長主張切成不超過 limit 的片段。"""
    parts: list[str] = []
    rest = text.strip()
    while len(rest) > limit:
        window = rest[:limit]
        cut = max(window.rfind(ch) for ch in "。；！？")
        if cut < limit // 2:
            cut = window.rfind("，")
        if cut < limit // 2:
            cut = limit - 1
        parts.append(rest[: cut + 1].strip())
        rest = rest[cut + 1 :].lstrip()
    if rest:
        parts.append(rest)
    return [p for p in parts if p]


def validate(
    raw, evidence: list[SearchHit], policy: AnswerPolicy = DEFAULT_POLICY
) -> ValidatedAnswer:
    # V1：結構
    errors = validate_answer(raw, policy.claim_types)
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

    # V2b：語言一致性（可選；避免模型整段用英文回答）
    if policy.min_cjk_ratio:
        for i, claim in enumerate(claims):
            ratio = _cjk_ratio(claim["text"])
            if ratio < policy.min_cjk_ratio:
                raise AnswerValidationError(
                    "claim_language",
                    f"claims[{i}] 中文比例過低（{ratio:.2f} < {policy.min_cjk_ratio:g}）",
                )

    # V3：正式決議須有官方議事證據（minutes 或 bill）
    kept: list[dict] = []
    dropped = 0
    for claim in claims:
        if claim["type"] == policy.formal_claim_type and not any(
            doc_type[cid] in policy.formal_doc_types for cid in claim["citation_ids"]
        ):
            dropped += 1
            continue
        kept.append(claim)
    if dropped:
        claims = kept
        if status == "answered":
            status = "partial"
        note = (
            "缺少正式議事紀錄佐證"
            f"（已移除 {dropped} 項 {policy.formal_claim_type} 主張）"
        )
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

    # V6：長度上限（過長時依句切分，不直接失敗）
    repaired: list[dict] = []
    for i, claim in enumerate(claims):
        text = claim["text"]
        if len(text) <= MAX_CLAIM_CHARS:
            repaired.append(claim)
            continue
        parts = _split_long_claim(text)
        if len(parts) <= 1 or any(len(p) > MAX_CLAIM_CHARS for p in parts):
            raise AnswerValidationError(
                "claim_too_long", f"claims[{i}] 超過 {MAX_CLAIM_CHARS} 字且無法切分"
            )
        repaired.extend({**claim, "text": part} for part in parts)
        warnings.append(
            f"claims[{i}] 過長（{len(text)} 字），已切成 {len(parts)} 則"
        )
    claims = repaired
    if len(missing) > MAX_MISSING_ITEMS:
        raise AnswerValidationError(
            "too_many_missing", f"missing 超過 {MAX_MISSING_ITEMS} 項"
        )

    # 去重：模型常把同一則主張寫兩次
    unique: list[dict] = []
    seen_texts: set[str] = set()
    for claim in claims:
        key = normalize(claim["text"])
        if key in seen_texts:
            continue
        seen_texts.add(key)
        unique.append(claim)
    if len(unique) != len(claims):
        warnings.append(f"已移除 {len(claims) - len(unique)} 則重複主張")
    claims = unique

    return ValidatedAnswer(status=status, claims=claims, missing=missing, warnings=warnings)
