"""切段（chunk-v1）：一段發言／一個議程為單位，過長才切分。"""

from __future__ import annotations

from council_rag.models import Chunk, Document
from council_rag.text import normalize
from pipeline.ingest.adapters import Turn

CHUNKER_VERSION = "chunk-v3"
MAX_CHARS = 1200
_SENTENCE_ENDS = "。！？；\n"


def index_text(
    text: str, speaker: str | None = None, title: str | None = None
) -> str:
    """索引文字：原文正規化，加上發言者姓名與文件標題。

    人名只出現在 speaker 欄位、案號常只出現在文件標題，兩者都要進索引。
    """
    parts = [normalize(text)]
    if speaker:
        parts.append(normalize(speaker))
    if title:
        parts.append(normalize(title))
    return " ".join(p for p in parts if p)


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    rest = text
    while len(rest) > max_chars:
        window = rest[:max_chars]
        cut = max(window.rfind(ch) for ch in _SENTENCE_ENDS)
        if cut < max_chars // 2:
            cut = max_chars - 1
        parts.append(rest[: cut + 1].strip())
        rest = rest[cut + 1 :].lstrip()
    if rest:
        parts.append(rest)
    return [p for p in parts if p]


def chunk_transcript(doc: Document, turns: list[Turn]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for turn in turns:
        parts = split_text(turn.text)
        for i, part in enumerate(parts, 1):
            suffix = f":s{i}" if len(parts) > 1 else ""
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}:t{turn.order:04d}-{turn.order:04d}{suffix}",
                    doc_id=doc.doc_id,
                    meeting_id=doc.meeting_id,
                    meeting_date=doc.meeting_date,
                    speaker=turn.speaker,
                    turn_start=turn.order,
                    turn_end=turn.order,
                    source_page=turn.source_page,
                    printed_page=turn.printed_page,
                    original_text=part,
                    search_text=index_text(part, turn.speaker, doc.title),
                )
            )
    return chunks


def chunk_bill(doc: Document, text: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    parts = split_text(text)
    for i, part in enumerate(parts, 1):
        suffix = f":s{i}" if len(parts) > 1 else ""
        chunks.append(
            Chunk(
                chunk_id=f"{doc.doc_id}:t0000-0000{suffix}",
                doc_id=doc.doc_id,
                meeting_id=doc.meeting_id,
                meeting_date=doc.meeting_date,
                speaker=None,
                turn_start=0,
                turn_end=0,
                source_page=None,
                printed_page=None,
                original_text=part,
                search_text=index_text(part, None, doc.title),
            )
        )
    return chunks


def chunk_plain(doc: Document, text: str) -> list[Chunk]:
    """無發言者的文字文件（例如會議摘要）：與議案共用切段規則。"""
    return chunk_bill(doc, text)
