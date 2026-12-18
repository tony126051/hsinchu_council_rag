#!/usr/bin/env python3
"""匯出 M0 選定案的原始快照切片，並產生 data/manifest.json。

可重現：讀取 data/raw/hf 下的上游 parquet 快照，依 SELECTION 切出
每份文件的原始紀錄，寫入 data/raw/<case>/，再以 sha256 建立 manifest。
再次執行只會更新 retrieved_at；文件內容與雜湊不變。

用法：
    .venv/bin/python scripts/export_case_snapshot.py
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"

CASE_ID = "hsq-songlin"
CASE_NAME = "新豐鄉松林國小周邊通學與人行安全"
OUT_DIR = RAW / CASE_ID

TRANSCRIPT_PARQUET = RAW / "hf" / "meet_transcript" / "hsq.parquet"
BILL_PARQUET = RAW / "hf" / "bill" / "hsq.parquet"

SOURCE_REVISION = "openfun/tw-cc-data@cc0cddb8e490fa37b2f7b41935ce67dc7ce378bd"
ATTRIBUTION = (
    "資料來源：歐噴資料庫（openfun/tw-cc-data），CC BY 4.0。"
    "原始來源：新竹縣議會及新竹縣政府公開資料。"
)

# 3 個場次逐字稿 + 2 件議案 = 5 份文件（母規格 3–5 份）。
SELECT_TRANSCRIPTS = [
    "hsq-20-r3-20240517-am",
    "hsq-20-r6-20251117-am",
    "hsq-20-r6-20251118-am",
]
SELECT_BILLS = [
    "交通旅遊類乙8號",
    "交通旅遊類乙417號",
]


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def transcript_title(sitting_code: str, meeting_date: str) -> str:
    # hsq-20-r6-20251117-am -> 第20屆第6次定期會；e -> 臨時會
    try:
        _, term, session, _, ampm = sitting_code.split("-")
        kind = "定期會" if session.startswith("r") else "臨時會"
        n = session[1:]
        period = "上午" if ampm == "am" else "下午"
        return f"新竹縣議會第{term}屆第{n}次{kind} {meeting_date} {period}質詢紀錄"
    except ValueError:
        return f"新竹縣議會逐字稿 {sitting_code}"


def write_jsonl(path: Path, records: list[dict]) -> None:
    lines = [
        json.dumps(r, ensure_ascii=False, sort_keys=True)
        for r in records
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_json(path: Path, record: dict) -> None:
    path.write_text(
        json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now().astimezone().isoformat(timespec="seconds")
    documents: list[dict] = []

    transcripts = pq.read_table(TRANSCRIPT_PARQUET).to_pylist()
    for sitting in SELECT_TRANSCRIPTS:
        turns = sorted(
            (r for r in transcripts if r["場次代碼"] == sitting),
            key=lambda r: r["順序"],
        )
        if not turns:
            raise SystemExit(f"找不到場次 {sitting}")
        path = OUT_DIR / f"{sitting}.jsonl"
        write_jsonl(path, turns)
        documents.append(
            {
                "doc_id": f"{sitting}-transcript",
                "meeting_id": sitting,
                "meeting_date": turns[0]["日期"],
                "title": transcript_title(sitting, turns[0]["日期"]),
                "doc_type": "transcript",
                "source_url": turns[0]["來源網址"],
                "retrieved_at": retrieved_at,
                "source_revision": SOURCE_REVISION,
                "sha256": sha256_of(path),
                "attribution": ATTRIBUTION,
                "raw_file": str(path.relative_to(ROOT)),
            }
        )

    bills = pq.read_table(BILL_PARQUET).to_pylist()
    for case_no in SELECT_BILLS:
        hit = [b for b in bills if b["案號"] == case_no]
        if len(hit) != 1:
            raise SystemExit(f"案號 {case_no} 命中 {len(hit)} 筆，預期 1 筆")
        bill = hit[0]
        path = OUT_DIR / f"{bill['代碼']}.json"
        write_json(path, bill)
        documents.append(
            {
                "doc_id": f"bill-{bill['代碼']}",
                "meeting_id": None,
                "meeting_date": None,
                "title": f"{bill['案號']}：{bill['案由']}",
                "doc_type": "bill",
                "source_url": bill["來源網址"],
                "retrieved_at": retrieved_at,
                "source_revision": SOURCE_REVISION,
                "sha256": sha256_of(path),
                "attribution": ATTRIBUTION,
                "raw_file": str(path.relative_to(ROOT)),
            }
        )

    documents.sort(key=lambda d: (d["meeting_date"] or "", d["doc_id"]))
    manifest = {
        "manifest_version": 1,
        "case_id": CASE_ID,
        "case_name": CASE_NAME,
        "created_at": retrieved_at,
        "chunker_version": "chunk-v1",
        "normalization_version": "norm-v1",
        "documents": documents,
    }
    out = ROOT / "data" / "manifest.json"
    out.write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )

    for d in documents:
        print(f"{d['doc_type']:10s} {d['doc_id']:45s} {d['sha256'][:12]}…  {d['title'][:40]}")
    print(f"\nmanifest: {out}（{len(documents)} 份文件）")


if __name__ == "__main__":
    main()
