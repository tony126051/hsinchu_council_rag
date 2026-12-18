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


def search(conn, case_id: str, query: str, case: dict, top_k: int = 8) -> SearchOutput:
    if not db.case_exists(conn, case_id):
        raise UnknownCase(case_id, db.list_cases(conn))

    terms = extract_terms(query, case, db.case_speakers(conn, case_id))
    if not terms:
        return SearchOutput(query, case_id, top_k, terms, 0, 0, [])

    rows = db.candidate_chunks(conn, case_id, [t.text for t in terms])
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
    hits = [
        SearchHit(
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
            matched_terms=matched,
            original_text=row["original_text"],
        )
        for rank, (score, row, matched) in enumerate(selected, 1)
    ]
    return SearchOutput(
        query=query,
        case_id=case_id,
        top_k=top_k,
        terms=terms,
        candidates=len(scored),
        matched_meetings=len(meetings),
        hits=hits,
    )
