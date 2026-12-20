"""共用資料型別。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Document:
    doc_id: str
    case_id: str
    meeting_id: str | None
    meeting_date: str | None
    title: str
    doc_type: str
    source_url: str | None
    retrieved_at: str | None
    source_revision: str | None
    sha256: str
    attribution: str | None
    raw_file: str | None


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    meeting_id: str | None
    meeting_date: str | None
    speaker: str | None
    turn_start: int
    turn_end: int
    source_page: str | None
    printed_page: str | None
    original_text: str
    search_text: str

    def to_record(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "meeting_id": self.meeting_id,
            "meeting_date": self.meeting_date,
            "speaker": self.speaker,
            "turn_start": self.turn_start,
            "turn_end": self.turn_end,
            "source_page": self.source_page,
            "printed_page": self.printed_page,
            "original_text": self.original_text,
            "search_text": self.search_text,
        }


@dataclass(frozen=True)
class SearchFilters:
    """檢索前的 metadata 過濾（空值表示不過濾）。"""

    doc_types: tuple[str, ...] = ()
    date_from: str | None = None
    date_to: str | None = None
    speaker: str | None = None


@dataclass(frozen=True)
class SearchHit:
    rank: int
    chunk_id: str
    score: float
    doc_id: str
    doc_type: str
    meeting_id: str | None
    meeting_date: str | None
    speaker: str | None
    turn_start: int
    turn_end: int
    source_page: str | None
    printed_page: str | None
    source_url: str | None
    matched_terms: tuple[str, ...]
    original_text: str
