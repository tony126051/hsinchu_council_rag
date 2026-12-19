#!/usr/bin/env python3
"""稽核題目集：欄位、gold evidence、組成與重複。

用法：
    .venv/bin/python scripts/audit_questions.py --questions eval/questions.jsonl
    .venv/bin/python scripts/audit_questions.py --questions eval/questions-v2.jsonl --show-gold
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from council_rag import db  # noqa: E402
from council_rag.text import normalize  # noqa: E402
from eval.runner import load_questions  # noqa: E402


def _common_span(fact: str, text: str) -> int:
    """正規化、去空白後的最長共同片段長度（用來提示可能對不上原文的 fact）。"""
    a = re.sub(r"\s+", "", normalize(fact))
    b = re.sub(r"\s+", "", normalize(text))
    if not a or not b:
        return 0
    match = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(
        0, len(a), 0, len(b)
    )
    return match.size


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--db", default="var/council.db")
    parser.add_argument("--show-gold", action="store_true", help="印出每題 gold 原文摘要")
    parser.add_argument("--max-chars", type=int, default=160)
    args = parser.parse_args()

    questions = load_questions(Path(args.questions))
    conn = db.connect(Path(args.db))
    problems: list[str] = []
    warnings: list[str] = []
    seen_text: dict[str, str] = {}
    composition = {"single_meeting": 0, "cross_meeting": 0, "insufficient": 0}

    for q in questions:
        qid = q["question_id"]
        if q["question"] in seen_text:
            problems.append(f"{qid}：題目文字與 {seen_text[q['question']]} 重複")
        seen_text[q["question"]] = qid

        gold_ids = [cid for group in q["gold_evidence_sets"] for cid in group]
        rows = db.chunks_by_ids(conn, gold_ids)
        for cid in gold_ids:
            if cid not in rows:
                problems.append(f"{qid}：gold id 不在索引中：{cid}")
        gold_text = "\n".join(
            rows[cid]["original_text"] for cid in gold_ids if cid in rows
        )
        for fact in q["expected_facts"]:
            if _common_span(fact, gold_text) < 4:
                warnings.append(f"{qid}：expected fact 與 gold 原文重疊很少：{fact[:40]}")

        if q["expected_status"] == "insufficient":
            composition["insufficient"] += 1
            if q["gold_evidence_sets"]:
                problems.append(f"{qid}：證據不足題不應有 gold_evidence_sets")
            if q["expected_facts"]:
                problems.append(f"{qid}：證據不足題不應有 expected_facts")
            if not q["forbidden_claims"]:
                problems.append(f"{qid}：證據不足題建議至少一個 forbidden_claims")
        else:
            if not q["gold_evidence_sets"]:
                problems.append(f"{qid}：有答案題必須有 gold_evidence_sets")
            if not q["expected_facts"]:
                problems.append(f"{qid}：有答案題必須有 expected_facts")
            spans = max(
                (
                    len({rows[cid]["meeting_id"] for cid in group if cid in rows and rows[cid]["meeting_id"]})
                    for group in q["gold_evidence_sets"]
                ),
                default=0,
            )
            composition["cross_meeting" if spans >= 2 else "single_meeting"] += 1

        if args.show_gold:
            print(f"### {qid}（{q['expected_status']}）{q['question']}")
            for group in q["gold_evidence_sets"]:
                for cid in group:
                    row = rows.get(cid)
                    excerpt = (row["original_text"] if row else "（不在索引）")
                    print(f"  [{cid}] {excerpt[: args.max_chars]}")

    print(f"題數：{len(questions)}")
    print(
        f"組成：單場 {composition['single_meeting']}、跨場 {composition['cross_meeting']}、"
        f"證據不足 {composition['insufficient']}"
    )
    if warnings:
        print("\n提醒（非錯誤，建議人工確認）：")
        for warning in warnings:
            print(f"  - {warning}")
    if problems:
        print("\n問題：")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("檢查結果：OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
