#!/usr/bin/env python3
"""從語料抽樣，請模型草擬評測題目（需要 COUNCIL_RAG_* 模型設定）。

每批 EVIDENCE 產生一組題目，gold evidence 就是該片段本身；另外用目前的
關鍵字檢索檢查「這題是否找得到自己的 gold 片段」，供人工篩選。

用法：
    .venv/bin/python scripts/draft_questions.py \
        --db var/council-2024.db --case hsq-2024 --limit 50 \
        --out eval/questions-2024-draft.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from council_rag import db  # noqa: E402
from council_rag.config import ConfigError, model_settings  # noqa: E402
from pipeline.answer.client import ModelError, OpenAIClient  # noqa: E402
from pipeline.retrieval.search import search  # noqa: E402

SYSTEM = """你是 RAG 評測題目作者。只根據使用者提供的 EVIDENCE 片段出題，
不得使用片段以外的知識，也不得提到片段編號或「根據片段」。"""

INSTRUCTIONS = """請為每一筆 EVIDENCE 各出一題，輸出 JSON 物件：
{"questions": [{"question": "...", "expected_facts": ["..."], "forbidden_claims": ["..."]}]}

規則：
1. 問題必須能只用該筆 EVIDENCE 回答，具體（人名、事項、時間），用繁體中文。
2. expected_facts 必須是 EVIDENCE 中的原文片段（可截短），1–4 項。
3. forbidden_claims 放似是而非的錯誤說法（例如把提案寫成決議），沒有就 []。
4. 順序與 EVIDENCE 相同，一筆一個元素，不要多也不要少。
5. 只輸出 JSON，不要說明。"""


def sample_chunks(rows: list, limit: int, min_chars: int) -> list:
    """依場次輪流取片段：先每個場次第一筆，再第二筆…，確保涵蓋不同會議。"""
    groups: dict[str, list] = {}
    for row in rows:
        if len(row["original_text"] or "") < min_chars:
            continue
        groups.setdefault(row["meeting_id"] or row["doc_id"], []).append(row)
    ordered = [sorted(g, key=lambda r: r["chunk_id"]) for _, g in sorted(groups.items())]
    picked = []
    i = 0
    while len(picked) < limit and any(i < len(g) for g in ordered):
        for group in ordered:
            if i < len(group):
                picked.append(group[i])
                if len(picked) >= limit:
                    break
        i += 1
    return picked


def build_messages(items: list) -> list[dict]:
    blocks = [
        f'<evidence id="{row["chunk_id"]}">\n{row["original_text"]}\n</evidence>'
        for row in items
    ]
    user = "\n\n".join(blocks) + f"\n\n共 {len(items)} 筆 EVIDENCE。\n\n" + INSTRUCTIONS
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user},
    ]


def parse_questions(raw: str, expected: int) -> list[dict]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"不是合法 JSON：{exc}") from exc
    items = payload.get("questions") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise ValueError("缺少 questions 陣列")
    if len(items) != expected:
        raise ValueError(f"題數 {len(items)} 與 EVIDENCE 數 {expected} 不符")
    return items


def clean(item: dict, case_id: str, chunk_id: str, qid: str, rank: int | None) -> dict | None:
    question = str(item.get("question") or "").strip()
    facts = [
        str(f).strip()
        for f in (item.get("expected_facts") or [])
        if str(f).strip()
    ]
    if not question or not facts:
        return None
    forbidden = [
        str(f).strip()
        for f in (item.get("forbidden_claims") or [])
        if str(f).strip()
    ]
    return {
        "question_id": qid,
        "case_id": case_id,
        "question": question,
        "expected_status": "answered",
        "expected_facts": facts[:4],
        "gold_evidence_sets": [[chunk_id]],
        "forbidden_claims": forbidden,
        "retrieval_rank": rank,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="var/council-2024.db")
    parser.add_argument("--case", default="hsq-2024")
    parser.add_argument("--case-file", default="")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--batch", type=int, default=10)
    parser.add_argument("--min-chars", type=int, default=150)
    parser.add_argument(
        "--doc-types",
        default="",
        help="只抽這些文件類型，逗號分隔（例：transcript 或 transcript,bill）",
    )
    parser.add_argument("--out", default="eval/questions-2024-draft.jsonl")
    args = parser.parse_args()

    try:
        settings = model_settings()
    except ConfigError as exc:
        raise SystemExit(str(exc))
    client = OpenAIClient(
        base_url=settings["base_url"],
        model=settings["model"],
        api_key=settings["api_key"],
        timeout=settings["timeout"],
    )
    case = {}
    if args.case_file:
        case = json.loads(Path(args.case_file).read_text(encoding="utf-8"))

    conn = db.connect(Path(args.db))
    rows = db.all_case_chunks(conn, args.case)
    if not rows:
        raise SystemExit(f"資料庫沒有 {args.case} 的片段")
    if args.doc_types:
        wanted = {t.strip() for t in args.doc_types.split(",") if t.strip()}
        type_of = dict(conn.execute("SELECT doc_id, doc_type FROM documents"))
        rows = [r for r in rows if type_of.get(r["doc_id"]) in wanted]
        if not rows:
            raise SystemExit(f"沒有符合 doc_types={sorted(wanted)} 的片段")
    picked = sample_chunks(rows, args.limit, args.min_chars)

    records: list[dict] = []
    rejected = 0
    for start in range(0, len(picked), args.batch):
        items = picked[start : start + args.batch]
        raw = None
        for attempt in (1, 2):
            try:
                raw = client.complete(build_messages(items))
                parsed = parse_questions(raw, len(items))
                break
            except (ModelError, ValueError) as exc:
                print(f"批次 {start // args.batch + 1} 嘗試 {attempt} 失敗：{exc}", file=sys.stderr)
                parsed = None
        if not parsed:
            continue
        for item, row in zip(parsed, items):
            out = search(conn, args.case, item.get("question", ""), case, 8)
            ids = [h.chunk_id for h in out.hits]
            rank = ids.index(row["chunk_id"]) + 1 if row["chunk_id"] in ids else None
            qid = f"D{len(records) + rejected + 1:03d}"
            record = clean(item, args.case, row["chunk_id"], qid, rank)
            if record is None:
                rejected += 1
                continue
            records.append(record)
        print(f"批次 {start // args.batch + 1}：累計 {len(records)} 題", file=sys.stderr)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    found = sum(1 for r in records if r["retrieval_rank"])
    print(f"寫入 {len(records)} 題（{found} 題檢索可命中自己的 gold）→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
