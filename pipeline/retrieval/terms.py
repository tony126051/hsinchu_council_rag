"""查詢詞彙抽取（terms-v1）。"""

from __future__ import annotations

from dataclasses import dataclass

from council_rag.text import normalize

MAX_TERMS = 40
PROTECTED_WEIGHT = 100
STOP_CHARS = frozenset(
    "的了是在嗎呢吧啊喔哦與和及就都也又而之其為以於個這那我你他她它們有沒不"
)


@dataclass(frozen=True)
class Term:
    text: str
    weight: int


def _is_cjk(ch: str) -> bool:
    return "\u3400" <= ch <= "\u9fff"


def _has_cjk(text: str) -> bool:
    return any(_is_cjk(ch) for ch in text)


def protected_terms(case: dict, names: list[str] | None = None) -> list[str]:
    """人名詞表與 case 中的錨點、地點、案號、保護詞、同義詞，最長優先。"""
    items: list[str] = list(names or [])
    for key in ("anchors", "schools", "locations", "case_numbers", "protected_terms"):
        items.extend(case.get(key) or [])
    for key, values in (case.get("synonyms") or {}).items():
        items.append(key)
        items.extend(values or [])
    normalized = {normalize(i) for i in items if i}
    normalized.discard("")
    return sorted(normalized, key=len, reverse=True)


def extract_terms(query: str, case: dict, names: list[str] | None = None) -> list[Term]:
    q = normalize(query)
    if not q:
        return []

    working = q
    terms: list[Term] = []
    for term in protected_terms(case, names):
        if term in working:
            terms.append(Term(term, PROTECTED_WEIGHT))
            working = working.replace(term, " ", 1)

    for segment in working.split():
        if _has_cjk(segment):
            length = len(segment)
            if length <= 4:
                grams = [segment] if length >= 2 else []
            else:
                grams = [
                    segment[i : i + n]
                    for n in (2, 3, 4)
                    for i in range(length - n + 1)
                ]
            for gram in grams:
                if all(ch in STOP_CHARS for ch in gram):
                    continue
                terms.append(Term(gram, len(gram)))
        else:
            terms.append(Term(segment, min(len(segment), 8)))

    best: dict[str, int] = {}
    for term in terms:
        best[term.text] = max(best.get(term.text, 0), term.weight)
    ordered = sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_TERMS]
    return [Term(text, weight) for text, weight in ordered]
