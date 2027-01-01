"""CLI：參數解析、輸出、結束碼（業務邏輯在 pipeline/*）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from council_rag import __version__, db
from council_rag.config import ConfigError, model_settings, resolve_db
from council_rag.contracts import ContractError
from council_rag.domain import DomainError, load_domain
from eval.runner import EvalError, load_questions, run_eval
from council_rag.models import SearchFilters
from pipeline.answer.client import ModelError, OpenAIClient
from pipeline.answer.prompt import DEFAULT_PROMPTS, make_prompt_pack
from pipeline.answer.render import render_answer
from pipeline.answer.service import ask
from pipeline.answer.validate import DEFAULT_POLICY, AnswerPolicy, AnswerValidationError
from pipeline.ingest.service import ingest_manifest
from pipeline.retrieval.search import SearchOutput, UnknownCase, search

CASE_FILE = Path(__file__).resolve().parent.parent / "data" / "case.json"
REPORTS_DIR = Path(__file__).resolve().parent.parent / "eval" / "reports"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="council_rag", description="可設定 Domain Pack 的 RAG CLI（檢索、回答、評測）"
    )
    parser.add_argument("--db", help="SQLite 路徑（預設 var/council.db）")
    parser.add_argument(
        "--domain",
        help="Domain Pack：目錄、domain.json 路徑或 domains/ 下的 id（選配）",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="匯入 manifest")
    p_ingest.add_argument("--manifest")
    p_ingest.add_argument("--dry-run", action="store_true")
    p_ingest.add_argument("--json", action="store_true")

    p_search = sub.add_parser("search", help="檢索片段")
    p_search.add_argument("--case", required=True)
    p_search.add_argument("--top-k", type=int, default=8)
    p_search.add_argument("--json", action="store_true")
    p_search.add_argument("query")

    p_ask = sub.add_parser("ask", help="回答問題並附引用")
    p_ask.add_argument("--case", required=True)
    p_ask.add_argument("--top-k", type=int, default=8)
    p_ask.add_argument("--no-refine", action="store_true", help="不做第二輪查證")
    p_ask.add_argument("--map-reduce", action="store_true", help="先逐筆抽取事實再回答")
    p_ask.add_argument("--turn-context", action="store_true", help="把命中片段擴展成完整發言輪次")
    p_ask.add_argument("--json", action="store_true")
    p_ask.add_argument("query")

    for p in (p_search, p_ask):
        p.add_argument(
            "--doc-type",
            action="append",
            choices=["transcript", "minutes", "bill", "other"],
            help="只搜尋這些文件型別（可重複）",
        )
        p.add_argument("--date-from", help="只搜尋此日期之後（YYYY-MM-DD）")
        p.add_argument("--date-to", help="只搜尋此日期之前（YYYY-MM-DD）")
        p.add_argument("--speaker", help="只搜尋這位發言者")

    p_eval = sub.add_parser("eval", help="跑評測")
    p_eval.add_argument("--set")
    p_eval.add_argument("--mode", choices=["retrieval", "full"], default="retrieval")
    p_eval.add_argument("--top-k", type=int, default=8)
    p_eval.add_argument("--map-reduce", action="store_true", help="先逐筆抽取事實再回答")
    p_eval.add_argument("--turn-context", action="store_true", help="把命中片段擴展成完整發言輪次")
    p_eval.add_argument("--out", help="報告輸出目錄（預設 eval/reports）")
    p_eval.add_argument("--json", action="store_true")
    return parser


def _error(code: str, message: str, details=None, as_json: bool = False) -> None:
    if as_json:
        payload = {"error": {"code": code, "message": message, "details": details}}
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
    else:
        print(f"錯誤：{message}", file=sys.stderr)


def _load_case(case_id: str, pack=None) -> dict:
    if pack is not None and pack.case:
        case = pack.case
        if not case.get("case_id") or case.get("case_id") == case_id:
            return case
    if not CASE_FILE.is_file():
        return {}
    case = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    return case if case.get("case_id") == case_id else {}


def _prompts(pack):
    if pack is None:
        return DEFAULT_PROMPTS
    return make_prompt_pack(pack.prompt_overrides, pack.prompt_version)


def _policy(pack) -> AnswerPolicy:
    if pack is None:
        return DEFAULT_POLICY
    return AnswerPolicy(
        claim_types=pack.claim_types or DEFAULT_POLICY.claim_types,
        formal_claim_type=pack.formal_claim_type or DEFAULT_POLICY.formal_claim_type,
        formal_doc_types=(
            frozenset(pack.formal_doc_types)
            if pack.formal_doc_types
            else DEFAULT_POLICY.formal_doc_types
        ),
        min_cjk_ratio=(
            pack.min_cjk_ratio
            if pack.min_cjk_ratio is not None
            else DEFAULT_POLICY.min_cjk_ratio
        ),
    )


def _db_path(args, pack=None):
    value = args.db or (str(pack.db) if pack is not None and pack.db else None)
    return resolve_db(value)


def _filters(args):
    doc_types = tuple(args.doc_type or ())
    if not (doc_types or args.date_from or args.date_to or args.speaker):
        return None
    return SearchFilters(
        doc_types=doc_types,
        date_from=args.date_from,
        date_to=args.date_to,
        speaker=args.speaker,
    )


def _cmd_ingest(args, pack=None) -> int:
    manifest = args.manifest or (str(pack.manifest) if pack and pack.manifest else None)
    if not manifest:
        _error(
            "missing_manifest",
            "請提供 --manifest，或在 Domain Pack 設定 source.manifest",
            as_json=args.json,
        )
        return 2
    stats = ingest_manifest(
        Path(manifest), _db_path(args, pack), dry_run=args.dry_run
    )
    if args.json:
        print(json.dumps(stats.to_dict(), ensure_ascii=False))
    else:
        d = stats.to_dict()["documents"]
        print(
            f"文件：{d['total']} 份（新增 {d['ingested']}、更新 {d['updated']}、"
            f"略過 {d['skipped']}、失敗 {d['failed']}）"
        )
        print(f"片段：寫入 {stats.chunks_inserted}")
        print(f"manifest sha256：{stats.manifest_sha256}")
    for err in stats.errors:
        _error("ingest_failed", f"{err['doc_id']}：{err['message']}", as_json=args.json)
    return 3 if stats.failed else 0


def _format_search(out: SearchOutput) -> str:
    lines = [
        "查詢詞：" + "、".join(f"{t.text}({t.weight})" for t in out.terms),
        f"候選 {out.candidates} 筆，涵蓋 {out.matched_meetings} 場，回傳 {len(out.hits)} 筆",
    ]
    if not out.hits:
        lines.append("已收錄本案資料中未找到符合片段。")
        return "\n".join(lines)
    for hit in out.hits:
        date = hit.meeting_date or "（無日期）"
        lines.append("")
        lines.append(
            f"[{hit.rank}] 分數 {hit.score:g}  {date}  {hit.speaker or '（無發言者）'}"
        )
        lines.append(f"    {hit.chunk_id}")
        pages = []
        if hit.source_page:
            pages.append(f"來源頁 {hit.source_page}")
        if hit.printed_page:
            pages.append(f"印刷頁 {hit.printed_page}")
        if not pages:
            pages.append(f"發言序 {hit.turn_start}")
        lines.append(f"    {'／'.join(pages)}   {hit.source_url or '（無公開連結）'}")
        lines.append(f"    {hit.original_text}")
    return "\n".join(lines)


def _cmd_search(args, pack=None) -> int:
    case = _load_case(args.case, pack)
    conn = db.connect(_db_path(args, pack))
    db.init_schema(conn)
    try:
        out = search(conn, args.case, args.query, case, args.top_k, _filters(args))
    finally:
        conn.close()

    if args.json:
        payload = {
            "query": out.query,
            "case_id": out.case_id,
            "top_k": out.top_k,
            "query_terms": [{"term": t.text, "weight": t.weight} for t in out.terms],
            "candidates": out.candidates,
            "matched_meetings": out.matched_meetings,
            "results": [
                {
                    "rank": h.rank,
                    "chunk_id": h.chunk_id,
                    "score": h.score,
                    "doc_id": h.doc_id,
                    "doc_type": h.doc_type,
                    "meeting_id": h.meeting_id,
                    "meeting_date": h.meeting_date,
                    "speaker": h.speaker,
                    "turn_start": h.turn_start,
                    "turn_end": h.turn_end,
                    "source_page": h.source_page,
                    "printed_page": h.printed_page,
                    "source_url": h.source_url,
                    "matched_terms": list(h.matched_terms),
                    "original_text": h.original_text,
                }
                for h in out.hits
            ],
        }
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(_format_search(out))
    return 0


def _cmd_ask(args, pack=None) -> int:
    try:
        settings = model_settings()
    except ConfigError as exc:
        _error("model_config", str(exc), as_json=args.json)
        return 4

    case = _load_case(args.case, pack)
    client = OpenAIClient(
        base_url=settings["base_url"],
        model=settings["model"],
        api_key=settings["api_key"],
        timeout=settings["timeout"],
    )
    conn = db.connect(_db_path(args, pack))
    db.init_schema(conn)
    try:
        out = ask(
            conn, args.case, args.query, case, client, args.top_k,
            model_info={
                "name": settings["model"],
                "endpoint": settings["base_url"],
            },
            refine=not args.no_refine,
            map_reduce=args.map_reduce,
            expand_turns=args.turn_context,
            prompts=_prompts(pack),
            policy=_policy(pack),
            filters=_filters(args),
        )
    finally:
        conn.close()

    if client.last_model:
        out.model["resolved_model"] = client.last_model
    if args.json:
        print(json.dumps(out.to_dict(), ensure_ascii=False))
    else:
        print(render_answer(out))
        if client.last_model and client.last_model != settings["model"]:
            print(f"\n模型：{settings['model']} → {client.last_model}")
    return 0


def _cmd_eval(args, pack=None) -> int:
    set_path = Path(args.set) if args.set else (pack.questions if pack else None)
    if set_path is None:
        _error(
            "missing_questions",
            "請提供 --set，或在 Domain Pack 設定 eval.questions",
            as_json=args.json,
        )
        return 2
    questions = load_questions(set_path)
    case_id = questions[0]["case_id"]
    case = _load_case(case_id, pack)
    if not case:
        print(f"警告：沒有 case_id={case_id} 的詞表設定，檢索詞表為空。", file=sys.stderr)

    client = None
    model_info = None
    if args.mode == "full":
        try:
            settings = model_settings()
        except ConfigError as exc:
            _error("model_config", str(exc), as_json=args.json)
            return 4
        client = OpenAIClient(
            base_url=settings["base_url"],
            model=settings["model"],
            api_key=settings["api_key"],
            timeout=settings["timeout"],
        )
        model_info = {"name": settings["model"], "endpoint": settings["base_url"]}

    conn = db.connect(_db_path(args, pack))
    db.init_schema(conn)
    try:
        report = run_eval(
            conn, case_id, case, questions,
            mode=args.mode, top_k=args.top_k, client=client, model_info=model_info,
            out_dir=Path(args.out) if args.out else REPORTS_DIR,
            questions_path=set_path,
            map_reduce=args.map_reduce,
            expand_turns=args.turn_context,
            prompts=_prompts(pack),
            policy=_policy(pack),
        )
    finally:
        conn.close()

    if args.json:
        print(json.dumps(report, ensure_ascii=False))
        return 0
    summary = report["summary"]
    comp = summary["composition"]
    print(f"模式：{report['mode']}　Top-k：{report['top_k']}")
    print(
        f"題型：單場 {comp['single_meeting']}、跨場 {comp['cross_meeting']}、"
        f"證據不足 {comp['insufficient']}"
    )
    ret = summary["retrieval"]
    print(f"檢索完整命中：{ret['hits']}/{ret['total']}（{'pass' if ret['pass'] else 'fail'}）")
    if "refusal" in summary:
        ref = summary["refusal"]
        print(f"拒答：{ref['correct']}/{ref['total']}（{'pass' if ref['pass'] else 'fail'}）")
        print(f"無效引用：{summary['invalid_citations']}")
        print(
            "提案當決議／禁止主張："
            f"{summary['decision_without_minutes'] + summary['forbidden_claims']}"
        )
        print("回答正確且引用支持：需人工核對（見報告）")
    files = report.get("report_files", {})
    print(f"報告：{files.get('json')}")
    print(f"      {files.get('md')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    as_json = getattr(args, "json", False)
    try:
        pack = load_domain(args.domain) if args.domain else None
        if args.command == "ingest":
            return _cmd_ingest(args, pack)
        if args.command == "search":
            return _cmd_search(args, pack)
        if args.command == "ask":
            return _cmd_ask(args, pack)
        if args.command == "eval":
            return _cmd_eval(args, pack)
    except UnknownCase as exc:
        _error("unknown_case", str(exc), as_json=as_json)
        return 3
    except ModelError as exc:
        _error(exc.code, str(exc), as_json=as_json)
        return 4
    except AnswerValidationError as exc:
        _error(exc.code, str(exc), as_json=as_json)
        return 5
    except (ContractError, ConfigError, DomainError, EvalError) as exc:
        _error("contract_error", str(exc), as_json=as_json)
        return 3
    except Exception as exc:  # noqa: BLE001 - CLI 邊界，回報而非堆疊
        _error("internal_error", f"{type(exc).__name__}: {exc}", as_json=as_json)
        return 1
    return 2
