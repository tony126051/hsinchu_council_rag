"""評測執行器：讀題目、跑 search／ask、算指標、輸出報告。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from council_rag import db
from pipeline.answer.client import ModelError
from pipeline.answer.prompt import DEFAULT_PROMPTS, PromptPack
from pipeline.answer.service import ask
from pipeline.answer.validate import DEFAULT_POLICY, AnswerPolicy, AnswerValidationError
from pipeline.retrieval.search import search

from eval.metrics import decision_without_minutes, forbidden_hits, retrieval_hit

QUESTION_FIELDS = (
    "question_id",
    "case_id",
    "question",
    "expected_status",
    "expected_facts",
    "gold_evidence_sets",
    "forbidden_claims",
)
VALID_STATUS = {"answered", "partial", "insufficient"}
RETRIEVAL_THRESHOLD = 6 / 7


class EvalError(ValueError):
    """題目集或評測設定有誤。"""


def load_questions(path: Path) -> list[dict]:
    questions: list[dict] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            q = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EvalError(f"第 {lineno} 行不是合法 JSON：{exc}") from exc
        for field in QUESTION_FIELDS:
            if field not in q:
                raise EvalError(f"第 {lineno} 行缺少 {field}")
        if q["expected_status"] not in VALID_STATUS:
            raise EvalError(f"第 {lineno} 行 expected_status 不合法：{q['expected_status']!r}")
        if q["question_id"] in seen:
            raise EvalError(f"question_id 重複：{q['question_id']}")
        seen.add(q["question_id"])
        questions.append(q)
    if not questions:
        raise EvalError("題目集是空的")
    return questions


def questions_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _meetings_of_gold_set(conn, ids: list[str]) -> set[str]:
    rows = db.chunks_by_ids(conn, ids)
    missing = [cid for cid in ids if cid not in rows]
    if missing:
        raise EvalError(f"gold evidence 不在索引中：{missing}")
    return {r["meeting_id"] for r in rows.values() if r["meeting_id"]}


def _composition(conn, questions: list[dict]) -> dict:
    counts = {"single_meeting": 0, "cross_meeting": 0, "insufficient": 0}
    for q in questions:
        if q["expected_status"] == "insufficient":
            counts["insufficient"] += 1
            continue
        spans = max(
            (len(_meetings_of_gold_set(conn, s)) for s in q["gold_evidence_sets"]),
            default=0,
        )
        counts["cross_meeting" if spans >= 2 else "single_meeting"] += 1
    return counts


def run_eval(
    conn,
    case_id: str,
    case: dict,
    questions: list[dict],
    *,
    mode: str = "retrieval",
    top_k: int = 8,
    client=None,
    model_info: dict | None = None,
    out_dir: Path | None = None,
    questions_path: Path | None = None,
    map_reduce: bool = False,
    expand_turns: bool = False,
    prompts: PromptPack | None = None,
    policy: AnswerPolicy | None = None,
) -> dict:
    prompts = prompts or DEFAULT_PROMPTS
    policy = policy or DEFAULT_POLICY
    if mode not in {"retrieval", "full"}:
        raise EvalError(f"未知模式：{mode}")
    if mode == "full" and client is None:
        raise EvalError("full 模式需要模型 client")
    if any(q["case_id"] != case_id for q in questions):
        raise EvalError("題目集的 case_id 與這次評測的 case 不一致")

    composition = _composition(conn, questions)
    records: list[dict] = []
    for q in questions:
        out = search(conn, q["case_id"], q["question"], case, top_k)
        retrieved = [h.chunk_id for h in out.hits]
        record: dict = {
            "question_id": q["question_id"],
            "question": q["question"],
            "expected_status": q["expected_status"],
            "expected_facts": q["expected_facts"],
            "candidates": out.candidates,
            "matched_meetings": out.matched_meetings,
            "retrieved_ids": retrieved,
        }
        if q["expected_status"] == "answered":
            hit, missing = retrieval_hit(q["gold_evidence_sets"], retrieved)
            record["retrieval_hit"] = hit
            record["missing_gold_ids"] = missing
        else:
            record["retrieval_hit"] = None
            record["missing_gold_ids"] = []
            record["insufficient_retrieved_any"] = bool(retrieved)

        if mode == "full":
            record["answer"] = None
            try:
                answer = ask(
                    conn, q["case_id"], q["question"], case, client, top_k, model_info,
                    map_reduce=map_reduce, expand_turns=expand_turns,
                    prompts=prompts, policy=policy,
                )
            except (AnswerValidationError, ModelError) as exc:
                record["auto"] = {
                    "status": "error",
                    "error": str(exc),
                    "invalid_citations": 0,
                    "forbidden_claims": [],
                    "decision_without_minutes": 0,
                }
            else:
                record["answer"] = answer.to_dict()
                texts = [c["text"] for c in answer.claims]
                record["auto"] = {
                    "status": answer.status,
                    "error": None,
                    "invalid_citations": sum(
                        1
                        for c in answer.claims
                        for cid in c["citation_ids"]
                        if cid not in answer.citations
                    ),
                    "forbidden_claims": forbidden_hits(texts, q["forbidden_claims"]),
                    "decision_without_minutes": decision_without_minutes(
                        answer.claims, answer.citations
                    ),
                }
            record["human"] = {"verdict": None, "note": ""}
        records.append(record)

    summary = _summarize(records, composition, mode)
    resolved_model = getattr(client, "last_model", None) if client is not None else None
    report_model = dict(model_info or {})
    if resolved_model:
        report_model["resolved_model"] = resolved_model
    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": mode,
        "top_k": top_k,
        "case_id": case_id,
        "config": {
            "manifest_sha256": db.get_meta(conn, "manifest_sha256"),
            "chunker_version": db.get_meta(conn, "chunker_version"),
            "normalization_version": db.get_meta(conn, "normalization_version"),
            "prompt_version": prompts.version if mode == "full" else None,
            "turn_context": expand_turns,
            "model": report_model,
            "questions_sha256": questions_sha256(questions_path) if questions_path else None,
        },
        "summary": summary,
        "questions": records,
    }
    if out_dir is not None:
        report["report_files"] = _write_report(report, out_dir)
    return report


def _summarize(records: list[dict], composition: dict, mode: str) -> dict:
    answerable = [r for r in records if r["expected_status"] != "insufficient"]
    hits = sum(1 for r in answerable if r["retrieval_hit"])
    total = len(answerable)
    summary: dict = {
        "composition": composition,
        "retrieval": {
            "hits": hits,
            "total": total,
            "pass": (hits / total >= RETRIEVAL_THRESHOLD) if total else False,
        },
    }
    if mode == "full":
        refusals = [r for r in records if r["expected_status"] == "insufficient"]
        correct = sum(
            1
            for r in refusals
            if r["auto"]["status"] == "insufficient"
            and r["answer"]
            and not r["answer"]["claims"]
        )
        autos = [r["auto"] for r in records if "auto" in r]
        summary["refusal"] = {
            "correct": correct,
            "total": len(refusals),
            "pass": correct == len(refusals),
        }
        summary["invalid_citations"] = sum(a["invalid_citations"] for a in autos)
        summary["decision_without_minutes"] = sum(
            a["decision_without_minutes"] for a in autos
        )
        summary["forbidden_claims"] = sum(len(a["forbidden_claims"]) for a in autos)
        summary["answer_supported"] = {
            "verified": 0,
            "total": total,
            "pass": None,
            "note": "需人工依 expected_facts 核對，不自動判定",
        }
    return summary


def _write_report(report: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = (
        report["generated_at"].replace(":", "").replace("+", "_").replace("-", "")
    )
    base = f"{stamp}-{report['mode']}"
    json_path = out_dir / f"{base}.json"
    md_path = out_dir / f"{base}.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(_render_markdown(report), encoding="utf-8")
    return {"json": str(json_path), "md": str(md_path)}


def _render_markdown(report: dict) -> str:
    s = report["summary"]
    c = report["config"]
    lines = [
        f"# 評測報告（{report['mode']}）",
        "",
        f"- 產生時間：{report['generated_at']}",
        f"- Case：`{report['case_id']}`　Top-k：{report['top_k']}",
        f"- manifest sha256：`{c['manifest_sha256'] or '（未記錄）'}`",
        f"- pipeline：chunker `{c['chunker_version']}`／normalization `{c['normalization_version']}`"
        + (f"／prompt `{c['prompt_version']}`" if c["prompt_version"] else ""),
    ]
    if c.get("model"):
        lines.append(f"- 模型：`{c['model'].get('name')}` @ `{c['model'].get('endpoint')}`")
    lines += [
        "",
        "## 摘要",
        "",
        "| 指標 | 結果 | 門檻 | 判定 |",
        "|---|---|---|---|",
    ]
    r = s["retrieval"]
    lines.append(
        f"| 檢索完整命中 | {r['hits']}/{r['total']} | ≥6/7 | {'pass' if r['pass'] else 'fail'} |"
    )
    if "refusal" in s:
        ref = s["refusal"]
        lines.append(
            f"| 拒答 | {ref['correct']}/{ref['total']} | 全數 | {'pass' if ref['pass'] else 'fail'} |"
        )
        lines.append(
            f"| 無效引用 | {s['invalid_citations']} | 0 | {'pass' if s['invalid_citations'] == 0 else 'fail'} |"
        )
        lines.append(
            f"| 提案當決議／禁止主張 | {s['decision_without_minutes'] + s['forbidden_claims']} | 0 | "
            f"{'pass' if s['decision_without_minutes'] + s['forbidden_claims'] == 0 else 'fail'} |"
        )
        lines.append("| 回答正確且引用支持 | 需人工核對 | ≥6/7 | pending |")
    comp = s["composition"]
    lines += [
        "",
        f"題型組成：單場 {comp['single_meeting']}、跨場 {comp['cross_meeting']}、"
        f"證據不足 {comp['insufficient']}",
        "",
        "## 題目",
        "",
        "| # | 題目 | 檢索命中 | 缺的 gold ids | 回答狀態 | 禁止主張命中 |",
        "|---|---|---|---|---|---|",
    ]
    for q in report["questions"]:
        hit = {True: "hit", False: "miss", None: "-"}[q["retrieval_hit"]]
        missing = "、".join(q["missing_gold_ids"]) or "-"
        status = q.get("auto", {}).get("status", "-")
        forbidden = "、".join(q.get("auto", {}).get("forbidden_claims", [])) or "-"
        lines.append(
            f"| {q['question_id']} | {q['question']} | {hit} | {missing} | {status} | {forbidden} |"
        )
    if report["mode"] == "full":
        lines += ["", "## 人工核對清單", ""]
        for q in report["questions"]:
            lines.append(f"- [ ] {q['question_id']}：{q['question']}")
            lines.append(f"  - 期望要點：{'；'.join(q['expected_facts']) or '（證據不足，應拒答）'}")
            lines.append(f"  - 實際狀態：{q['auto']['status']}　引用支持：待填　備註：")
            if q["auto"].get("error"):
                lines.append(f"  - 錯誤：{q['auto']['error']}")
    lines.append("")
    return "\n".join(lines)
