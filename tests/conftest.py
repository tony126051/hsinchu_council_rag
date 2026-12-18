"""最小測試資料：2 場會議逐字稿 + 1 件議案（明確標示為 fixture，非實績）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

CASE_ID = "test-case"
ATTRIBUTION = "測試資料（非真實議會內容）"


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records) + "\n",
        encoding="utf-8",
    )


def _doc(
    root: Path,
    *,
    doc_id: str,
    raw_file: Path,
    meeting_id: str | None,
    meeting_date: str | None,
    title: str,
    doc_type: str,
    source_url: str,
) -> dict:
    return {
        "doc_id": doc_id,
        "meeting_id": meeting_id,
        "meeting_date": meeting_date,
        "title": title,
        "doc_type": doc_type,
        "source_url": source_url,
        "retrieved_at": "2026-01-01T00:00:00+08:00",
        "source_revision": "fixture@1",
        "sha256": sha256_of(raw_file),
        "attribution": ATTRIBUTION,
        "raw_file": str(raw_file.relative_to(root)),
    }


@pytest.fixture
def mini_project(tmp_path: Path) -> dict:
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)

    m1 = [
        {"場次代碼": "hsq-test-1-20240101-am", "日期": "2024-01-01", "順序": 0,
         "姓名": "王議員", "職稱": "議員",
         "發言內容": "松林國小前的通學步道太窄，學童走在車道上。",
         "來源頁碼": "10", "印刷頁碼": "8", "來源網址": "https://example.org/m1.pdf"},
        {"場次代碼": "hsq-test-1-20240101-am", "日期": "2024-01-01", "順序": 1,
         "姓名": "李處長", "職稱": "處長",
         "發言內容": "本府已向中央爭取通學步道改善經費。",
         "來源頁碼": "10", "印刷頁碼": "8", "來源網址": "https://example.org/m1.pdf"},
        {"場次代碼": "hsq-test-1-20240101-am", "日期": "2024-01-01", "順序": 2,
         "姓名": "王議員", "職稱": "議員",
         "發言內容": "好。",
         "來源頁碼": "11", "印刷頁碼": "9", "來源網址": "https://example.org/m1.pdf"},
    ]
    m2 = [
        {"場次代碼": "hsq-test-2-20250101-am", "日期": "2025-01-01", "順序": 0,
         "姓名": "陳議員", "職稱": "議員",
         "發言內容": "松林國小周邊人行道施工造成交通打結，家長抱怨。",
         "來源頁碼": "20", "印刷頁碼": "18", "來源網址": "https://example.org/m2.pdf"},
        {"場次代碼": "hsq-test-2-20250101-am", "日期": "2025-01-01", "順序": 1,
         "姓名": "李處長", "職稱": "處長",
         "發言內容": "已要求新豐鄉公所改善標線。",
         "來源頁碼": "20", "印刷頁碼": "18", "來源網址": "https://example.org/m2.pdf"},
    ]
    bill = {
        "代碼": "hsq-testbill-000001", "案號": "交通旅遊類乙99號",
        "案由": "建請改善松林國小通學步道。",
        "說明": "本案已於113年函復新竹縣議會。",
        "審查意見": None, "議決": "辦理中", "備註": "承辦單位：交通旅遊處",
        "提案人": "王議員", "連署人": "陳議員",
        "來源網址": "https://example.org/bill99",
    }

    m1_path = raw / "m1.jsonl"
    m2_path = raw / "m2.jsonl"
    bill_path = raw / "bill99.json"
    _write_jsonl(m1_path, m1)
    _write_jsonl(m2_path, m2)
    bill_path.write_text(json.dumps(bill, ensure_ascii=False, sort_keys=True), encoding="utf-8")

    docs = [
        _doc(tmp_path, doc_id="hsq-test-1-20240101-am-transcript", raw_file=m1_path,
             meeting_id="hsq-test-1-20240101-am", meeting_date="2024-01-01",
             title="測試會議一", doc_type="transcript", source_url="https://example.org/m1.pdf"),
        _doc(tmp_path, doc_id="hsq-test-2-20250101-am-transcript", raw_file=m2_path,
             meeting_id="hsq-test-2-20250101-am", meeting_date="2025-01-01",
             title="測試會議二", doc_type="transcript", source_url="https://example.org/m2.pdf"),
        _doc(tmp_path, doc_id="bill-hsq-testbill-000001", raw_file=bill_path,
             meeting_id=None, meeting_date=None,
             title="交通旅遊類乙99號：建請改善松林國小通學步道。", doc_type="bill",
             source_url="https://example.org/bill99"),
    ]
    manifest = {
        "manifest_version": 1,
        "case_id": CASE_ID,
        "case_name": "測試案（fixture）",
        "created_at": "2026-01-01T00:00:00+08:00",
        "chunker_version": "chunk-v1",
        "normalization_version": "norm-v1",
        "documents": docs,
    }
    manifest_path = tmp_path / "data" / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
    )
    return {
        "root": tmp_path,
        "manifest": manifest_path,
        "db": tmp_path / "var" / "test.db",
        "chunks_out": tmp_path / "data" / "chunks.jsonl",
        "case_id": CASE_ID,
    }
