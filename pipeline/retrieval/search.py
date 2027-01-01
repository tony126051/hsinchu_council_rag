"""檢索：候選（instr）→ 詞權重評分 → 決定性排序 → 跨場覆蓋。"""

from __future__ import annotations

from dataclasses import dataclass

from council_rag import db
from council_rag.models import SearchHit
from council_rag.text import normalize
from pipeline.retrieval.diversify import diversify
from pipeline.retrieval.terms import Term, extract_terms


class UnknownCase(LookupError):
    def __init__(self, case_id: str, known: list[str]):
        self.case_id = case_id
        self.known = known
        super().__init__(f"資料庫沒有 case_id={case_id!r}；已知：{', '.join(known) or '（無）'}")


@dataclass
class SearchOutput:
    query: str
    case_id: str
    top_k: int
    terms: list[Term]
    candidates: int
    matched_meetings: int
    hits: list[SearchHit]


def scope_query(query: str, case: dict, names: list[str]) -> str:
    """只有人名、沒有案例錨點詞時，用錨點補上主題範圍。

    人名查詢（如「某人與某人各質疑什麼」）若沒有任何錨點（校名／地點），
    會把同名發言者在無關議題的段落一起拉進來；補上錨點可聚焦本案。
    """
    q = normalize(query)
    anchor_terms = [a for a in (case.get("anchors") or case.get("schools") or []) if a]
    anchors = [a for a in anchor_terms if normalize(a) in q]
    if anchors or not any(normalize(n) in q for n in names):
        return query
    joined = " ".join(anchor_terms)
    return f"{query} {joined}" if joined else query


def search(
    conn,
    case_id: str,
    query: str,
    case: dict,
    top_k: int = 8,
    filters=None,
) -> SearchOutput:
    if not db.case_exists(conn, case_id):
        raise UnknownCase(case_id, db.list_cases(conn))

    names = db.case_speakers(conn, case_id)
    terms = extract_terms(scope_query(query, case, names), case, names)
    if not terms:
        return SearchOutput(query, case_id, top_k, terms, 0, 0, [])

    rows = db.candidate_chunks(conn, case_id, [t.text for t in terms], filters)
    normalized_query = normalize(query)

    scored: list[tuple[float, object, tuple[str, ...]]] = []
    for row in rows:
        search_text = row["search_text"]
        score = 0.0
        matched: list[str] = []
        for term in terms:
            tf = search_text.count(term.text)
            if tf:
                score += min(tf, 5) * term.weight
                matched.append(term.text)
        if len(normalized_query) >= 4 and normalized_query in search_text:
            score += 10
        if score > 0:
            scored.append((score, row, tuple(matched)))

    scored.sort(
        key=lambda item: (-item[0], item[1]["meeting_date"] or "", item[1]["chunk_id"])
    )
    selected = diversify(scored, top_k)

    meetings = {row["meeting_id"] for _, row, _ in scored if row["meeting_id"]}
    hits = [row_to_hit(row, rank, score, matched) for rank, (score, row, matched) in enumerate(selected, 1)]
    return SearchOutput(
        query=query,
        case_id=case_id,
        top_k=top_k,
        terms=terms,
        candidates=len(scored),
        matched_meetings=len(meetings),
        hits=hits,
    )


def row_to_hit(row, rank: int, score: float, matched_terms) -> SearchHit:
    return SearchHit(
        rank=rank,
        chunk_id=row["chunk_id"],
        score=score,
        doc_id=row["doc_id"],
        doc_type=row["doc_type"],
        meeting_id=row["meeting_id"],
        meeting_date=row["meeting_date"],
        speaker=row["speaker"],
        turn_start=row["turn_start"],
        turn_end=row["turn_end"],
        source_page=row["source_page"],
        printed_page=row["printed_page"],
        source_url=row["source_url"],
        matched_terms=tuple(matched_terms),
        original_text=row["original_text"],
    )


def expand_hits_to_turns(conn, hits: list[SearchHit]) -> list[SearchHit]:
    """把命中片段擴展成所屬完整發言輪次（small-to-big），保持順序、去重。"""
    ordered_ids: list[str] = []
    seen: set[str] = set()
    score_by_id: dict[str, float] = {}
    terms_by_id: dict[str, tuple[str, ...]] = {}
    for hit in hits:
        siblings = db.turn_chunk_ids(
            conn, hit.doc_id, hit.turn_start, hit.turn_end
        ) or [hit.chunk_id]
        for cid in siblings:
            if cid not in seen:
                seen.add(cid)
                ordered_ids.append(cid)
                score_by_id[cid] = hit.score
                terms_by_id[cid] = hit.matched_terms
    rows = db.chunks_by_ids(conn, ordered_ids)
    expanded: list[SearchHit] = []
    for rank, cid in enumerate(ordered_ids, 1):
        row = rows.get(cid)
        if row is not None:
            expanded.append(
                row_to_hit(row, rank, score_by_id.get(cid, 0.0), terms_by_id.get(cid, ()))
            )
    return expanded
