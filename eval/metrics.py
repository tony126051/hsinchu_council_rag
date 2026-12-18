"""評測指標。"""

from __future__ import annotations

FORMAL_DOC_TYPES = {"minutes", "bill"}


def retrieval_hit(
    gold_sets: list[list[str]], retrieved: list[str]
) -> tuple[bool, list[str]]:
    """任一個 gold set 全部被檢索到即算完整命中。

    回傳 (是否命中, 最接近的集合還缺哪些 id)。
    """
    retrieved_set = set(retrieved)
    best_missing: list[str] | None = None
    for gold in gold_sets:
        missing = [cid for cid in gold if cid not in retrieved_set]
        if not missing:
            return True, []
        if best_missing is None or len(missing) < len(best_missing):
            best_missing = missing
    return False, best_missing or []


def forbidden_hits(texts: list[str], forbidden: list[str]) -> list[str]:
    return [f for f in forbidden if any(f in t for t in texts)]


def decision_without_minutes(claims: list[dict], citations: dict) -> int:
    """formal_decision 主張中，沒有 minutes/bill 引用的筆數（正常契約下應為 0）。"""
    count = 0
    for claim in claims:
        if claim.get("type") != "formal_decision":
            continue
        ids = claim.get("citation_ids") or []
        if not any(citations.get(cid, {}).get("doc_type") in FORMAL_DOC_TYPES for cid in ids):
            count += 1
    return count
