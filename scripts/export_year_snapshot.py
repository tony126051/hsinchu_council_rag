#!/usr/bin/env python3
"""匯出指定年度的新竹縣議會快照，並產生 data/manifest-<year>.json。

可重現：讀 data/raw/hf 的上游 parquet，依年份與議會代碼切出：
- 逐字稿：每個場次一份 JSONL
- 會議摘要（meet_note）：每筆一份 JSON，doc_type=other
- 議案（bill）：每筆一份 JSON（注意：上游沒有日期，全部納入）

用法：
    .venv/bin/python scripts/export_year_snapshot.py --year 2024
    .venv/bin/python scripts/export_year_snapshot.py --year 2024 --no-bills
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"

COUNCIL = "hsq"
COUNCIL_NAME = "新竹縣議會"

SOURCE_REVISION = "openfun/tw-cc-data@cc0cddb8e490fa37b2f7b41935ce67dc7ce378bd"
ATTRIBUTION = (
    "資料來源：歐噴資料庫（openfun/tw-cc-data），CC BY 4.0。"
    "原始來源：新竹縣議會及新竹縣政府公開資料。"
)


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
        return f"{COUNCIL_NAME}第{term}屆第{n}次{kind} {meeting_date} {period}質詢紀錄"
    except ValueError:
        return f"{COUNCIL_NAME}逐字稿 {sitting_code}"


def write_jsonl(path: Path, records: list[dict]) -> None:
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_json(path: Path, record: dict) -> None:
    path.write_text(
        json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


def document(
    *,
    doc_id: str,
    doc_type: str,
    title: str,
    path: Path,
    retrieved_at: str,
    meeting_id: str | None = None,
    meeting_date: str | None = None,
    source_url: str | None = None,
) -> dict:
    return {
        "doc_id": doc_id,
        "meeting_id": meeting_id,
        "meeting_date": meeting_date,
        "title": title,
        "doc_type": doc_type,
        "source_url": source_url,
        "retrieved_at": retrieved_at,
        "source_revision": SOURCE_REVISION,
        "sha256": sha256_of(path),
        "attribution": ATTRIBUTION,
        "raw_file": str(path.relative_to(ROOT)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument(
        "--bills",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="是否納入議案（上游無日期，全部納入）",
    )
    args = parser.parse_args()

    year = args.year
    out_dir = RAW / f"{COUNCIL}-{year}"
    (out_dir / "transcripts").mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now().astimezone().isoformat(timespec="seconds")
    documents: list[dict] = []

    transcripts = pq.read_table(RAW / "hf" / "meet_transcript" / "hsq.parquet").to_pylist()
    by_sitting: dict[str, list[dict]] = {}
    for row in transcripts:
        if str(row["日期"]).startswith(str(year)):
            by_sitting.setdefault(row["場次代碼"], []).append(row)
    for sitting, turns in sorted(by_sitting.items()):
        turns.sort(key=lambda r: r["順序"])
        path = out_dir / "transcripts" / f"{sitting}.jsonl"
        write_jsonl(path, turns)
        documents.append(
            document(
                doc_id=f"{sitting}-transcript",
                doc_type="transcript",
                title=transcript_title(sitting, turns[0]["日期"]),
                path=path,
                retrieved_at=retrieved_at,
                meeting_id=sitting,
                meeting_date=turns[0]["日期"],
                source_url=turns[0]["來源網址"],
            )
        )

    notes = pq.read_table(RAW / "hf" / "meet_note" / "data.parquet").to_pylist()
    selected_notes = [
        n
        for n in notes
        if n["議會代碼"] == COUNCIL and str(n["日期"]).startswith(str(year))
    ]
    (out_dir / "notes").mkdir(parents=True, exist_ok=True)
    for note in selected_notes:
        path = out_dir / "notes" / f"{note['代碼']}.json"
        write_json(path, note)
        documents.append(
            document(
                doc_id=note["代碼"],
                doc_type="other",
                title=f"{COUNCIL_NAME}會議摘要 {note['日期']} {note['場次代碼']}",
                path=path,
                retrieved_at=retrieved_at,
                meeting_id=note["會議代碼"],
                meeting_date=note["日期"],
                source_url=note["來源網址"],
            )
        )

    if args.bills:
        bills = pq.read_table(RAW / "hf" / "bill" / "hsq.parquet").to_pylist()
        (out_dir / "bills").mkdir(parents=True, exist_ok=True)
        for bill in bills:
            path = out_dir / "bills" / f"{bill['代碼']}.json"
            write_json(path, bill)
            documents.append(
                document(
                    doc_id=f"bill-{bill['代碼']}",
                    doc_type="bill",
                    title=f"{bill['案號']}：{bill['案由']}",
                    path=path,
                    retrieved_at=retrieved_at,
                    source_url=bill["來源網址"],
                )
            )

    documents.sort(key=lambda d: (d["meeting_date"] or "", d["doc_id"]))
    manifest = {
        "manifest_version": 1,
        "case_id": f"{COUNCIL}-{year}",
        "case_name": f"{COUNCIL_NAME} {year} 年度資料"
        + ("（含無日期議案）" if args.bills else ""),
        "created_at": retrieved_at,
        "chunker_version": "chunk-v2",
        "normalization_version": "norm-v1",
        "documents": documents,
    }
    out = ROOT / "data" / f"manifest-{year}.json"
    out.write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )

    counts: dict[str, int] = {}
    for d in documents:
        counts[d["doc_type"]] = counts.get(d["doc_type"], 0) + 1
    print(
        f"年度 {year}：文件 {len(documents)} 份 "
        + "、".join(f"{k} {v}" for k, v in sorted(counts.items()))
    )
    print(f"manifest: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
