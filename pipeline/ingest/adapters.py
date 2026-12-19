"""來源格式轉接：逐字稿 JSONL、議案 JSON → 統一 Turn 或文字。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Turn:
    order: int
    speaker: str | None
    text: str
    source_page: str | None
    printed_page: str | None


def _opt(value) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def transcript_turns(path: Path) -> list[Turn]:
    """逐字稿切片（每行一筆原始發言紀錄）。"""
    turns: list[Turn] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            text = (rec.get("發言內容") or "").strip()
            if not text:
                continue
            turns.append(
                Turn(
                    order=int(rec["順序"]),
                    speaker=_opt(rec.get("姓名")),
                    text=text,
                    source_page=_opt(rec.get("來源頁碼")),
                    printed_page=_opt(rec.get("印刷頁碼")),
                )
            )
    turns.sort(key=lambda t: t.order)
    return turns


_BILL_FIELDS = ("案由", "說明", "審查意見", "議決", "備註")


def bill_text(bill: dict) -> str:
    """把議案紀錄渲染成保留原文字段的文字（不加摘要、不改寫）。"""
    parts = []
    for field in _BILL_FIELDS:
        value = bill.get(field)
        if value is None:
            continue
        value = str(value).strip()
        if value:
            parts.append(f"{field}：{value}")
    return "\n".join(parts)


def load_bill(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def note_text(note: dict) -> str:
    """會議摘要：保留日期與摘要原文（doc_type=other，不算正式議事文件）。"""
    parts = []
    if note.get("日期"):
        parts.append(f"日期：{note['日期']}")
    summary = (note.get("摘要內容") or "").strip()
    if summary:
        parts.append(summary)
    return "\n".join(parts)
