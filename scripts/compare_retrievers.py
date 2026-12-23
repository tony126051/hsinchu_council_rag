#!/usr/bin/env python3
"""比較關鍵字 baseline、embedding、混合（RRF）與 reranker（同一組題目）。

真的跑 embedding（任何 OpenAI-compatible embeddings endpoint）：
    export OPENROUTER_API_KEY=...          # 雲端服務才需要
    .venv/bin/python scripts/compare_retrievers.py \
        --base-url https://openrouter.ai/api/v1 \
        --model nvidia/nemotron-3.5-embed-8b

    # Voyage AI（雲端；金鑰放 VOYAGE_API_KEY，勿加 --dimensions）：
    .venv/bin/python scripts/compare_retrievers.py \
        --base-url https://api.voyageai.com/v1 \
        --model voyage-4 --input-type --batch 8 --pause 21

    # 加上 Voyage reranker（候選由關鍵字 baseline 取）：
    .venv/bin/python scripts/compare_retrievers.py \
        --base-url https://api.voyageai.com/v1 \
        --model voyage-4 --input-type \
        --rerank-model rerank-2.5 --rerank-candidates 20

    # 本機 Ollama（不需金鑰）：
    .venv/bin/python scripts/compare_retrievers.py \
        --base-url http://127.0.0.1:11434/v1 --model bge-m3

沒有金鑰時先驗證流程（用確定性的字元 n-gram 向量，只驗證管線，不代表語意品質）：
    .venv/bin/python scripts/compare_retrievers.py --self-test
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from council_rag import db  # noqa: E402
from council_rag.config import ConfigError, model_settings  # noqa: E402
from council_rag.domain import load_domain  # noqa: E402
from eval.metrics import retrieval_hit  # noqa: E402
from eval.runner import load_questions  # noqa: E402
from pipeline.answer.client import ModelError, OpenAIClient  # noqa: E402
from pipeline.retrieval.diversify import diversify  # noqa: E402
from pipeline.retrieval.search import search  # noqa: E402

BATCH = 32
RRF_K = 60

REWRITE_SYSTEM = """你是檢索查詢改寫器。把使用者的問題改寫成 1–3 個適合檢索的查詢：
保留原意並補上語料中可能出現的關鍵詞；若問題包含多個子問，拆開成各自的查詢。
只輸出 JSON：{"queries": ["查詢一", "查詢二"]}"""


def _post_json(url: str, payload: dict, api_key: str, timeout: float, what: str) -> dict:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    for attempt in range(8):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if exc.code == 429 and attempt < 7:
                retry_after = (exc.headers or {}).get("Retry-After")
                wait = float(retry_after) if retry_after else min(90, 30 * (attempt + 1))
                time.sleep(wait)
                continue
            raise SystemExit(f"{what} 失敗：HTTP {exc.code}：{detail}")
        except (urllib.error.URLError, TimeoutError) as exc:
            raise SystemExit(f"{what} 服務連線失敗：{exc}")
    raise SystemExit(f"{what} 失敗：重試次數用盡")


class Embedder:
    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        raise NotImplementedError


class OpenAICompatibleEmbedder(Embedder):
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        dimensions: int | None = None,
        timeout: float = 240.0,
        input_type: bool = False,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.dimensions = dimensions
        self.timeout = timeout
        self.input_type = input_type

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        # 不送 encoding_format：OpenAI-compatible 服務預設就是 float，
        # 但 Voyage 只接受 null/base64，送 "float" 會被 400 拒絕。
        payload: dict = {"model": self.model, "input": texts}
        if self.input_type:
            payload["input_type"] = "document" if kind == "document" else "query"
        if self.dimensions:
            payload["dimensions"] = self.dimensions
        body = _post_json(
            f"{self.base_url}/embeddings", payload, self.api_key, self.timeout, "embedding"
        )
        data = sorted(body["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in data]


class SelfTestEmbedder(Embedder):
    """確定性的字元 n-gram 雜湊向量：只驗證流程，不代表語意檢索品質。"""

    DIM = 256

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        result = []
        for text in texts:
            vec = [0.0] * self.DIM
            for n in (1, 2):
                for i in range(len(text) - n + 1):
                    gram = text[i : i + n]
                    h = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16)
                    vec[h % self.DIM] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            result.append([v / norm for v in vec])
        return result


class Reranker:
    def rerank(self, query: str, documents: list[str], top_k: int | None = None) -> list[int]:
        raise NotImplementedError


class VoyageReranker(Reranker):
    """Voyage rerank API：回傳依相關度排序的文件索引。"""

    def __init__(
        self, base_url: str, model: str, api_key: str = "", timeout: float = 240.0
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def rerank_scored(
        self, query: str, documents: list[str], top_k: int | None = None
    ) -> list[tuple[int, float]]:
        payload: dict = {"model": self.model, "query": query, "documents": documents}
        if top_k:
            payload["top_k"] = top_k
        body = _post_json(
            f"{self.base_url}/rerank", payload, self.api_key, self.timeout, "rerank"
        )
        data = sorted(body["data"], key=lambda item: -item["relevance_score"])
        return [(item["index"], item["relevance_score"]) for item in data]

    def rerank(self, query: str, documents: list[str], top_k: int | None = None) -> list[int]:
        return [index for index, _ in self.rerank_scored(query, documents, top_k)]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def rrf(
    rankings: list[list[str]], k: int = RRF_K, weights: list[float] | None = None
) -> list[str]:
    """Reciprocal Rank Fusion：合併多個排名清單（可加權）。"""
    weights = weights or [1.0] * len(rankings)
    scores: dict[str, float] = {}
    for ranking, weight in zip(rankings, weights):
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + weight / (k + rank)
    return sorted(scores, key=lambda item: (-scores[item], item))


def cached_rewrite(
    client, question: str, cache: dict[str, list[str]], cache_path: Path
) -> list[str]:
    """用模型把問題改寫成子查詢；以問題文字快取。"""
    key = hashlib.sha256(question.encode("utf-8")).hexdigest()
    if key in cache:
        return cache[key]
    queries: list[str] = []
    try:
        raw = client.complete(
            [
                {"role": "system", "content": REWRITE_SYSTEM},
                {"role": "user", "content": question},
            ]
        )
        items = json.loads(raw).get("queries") or []
        queries = [str(q).strip() for q in items if str(q).strip()][:3]
    except (ModelError, ValueError, AttributeError, TypeError):
        queries = []
    if not queries:
        queries = [question]
    cache[key] = queries
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return queries


def cached_embed(
    embedder: Embedder,
    texts: list[str],
    cache_path: Path,
    model_key: str,
    batch: int = BATCH,
    pause: float = 0.0,
    kind: str = "document",
) -> list[list[float]]:
    cache: dict[str, list[float]] = {}
    if cache_path.is_file():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    keys = [
        hashlib.sha256((model_key + "\x00" + text).encode("utf-8")).hexdigest()
        for text in texts
    ]
    todo = [(k, t) for k, t in zip(keys, texts) if k not in cache]
    if todo:
        print(f"取得 {len(todo)} 筆 {kind} embedding（{len(texts) - len(todo)} 筆來自快取）…", file=sys.stderr)
    for i in range(0, len(todo), batch):
        if i and pause:
            time.sleep(pause)
        part = todo[i : i + batch]
        vectors = embedder.embed([t for _, t in part], kind)
        for (key, _), vector in zip(part, vectors):
            cache[key] = vector
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache), encoding="utf-8")
        print(f"  {min(i + batch, len(todo))}/{len(todo)}", file=sys.stderr)
    return [cache[key] for key in keys]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions")
    parser.add_argument("--db")
    parser.add_argument("--case-file", default="data/case.json")
    parser.add_argument("--domain", default="", help="Domain Pack（id、目錄或 domain.json）")
    parser.add_argument("--base-url", default="https://openrouter.ai/api/v1")
    parser.add_argument("--model", default="nvidia/nemotron-3.5-embed-8b")
    parser.add_argument("--dimensions", type=int, default=None)
    parser.add_argument(
        "--input-type",
        action="store_true",
        help="送 input_type=document/query（Voyage 等支援非對稱編碼的服務）",
    )
    parser.add_argument(
        "--rewrite",
        action="store_true",
        help="先用模型把問題改寫成子查詢，再合併檢索結果（需 COUNCIL_RAG_*）",
    )
    parser.add_argument("--rerank-model", default="", help="例：rerank-2.5（Voyage）")
    parser.add_argument(
        "--rerank-candidates",
        type=int,
        default=20,
        help="reranker 的候選數（由關鍵字 baseline 取）",
    )
    parser.add_argument(
        "--rerank-source",
        choices=["baseline", "embedding", "union"],
        default="baseline",
        help="reranker 的候選來源：baseline、embedding 或兩者聯集",
    )
    parser.add_argument(
        "--rerank-max-chars",
        type=int,
        default=0,
        help="送 rerank 前截斷每份文件字數（0=不截斷；免費層限速時用）",
    )
    parser.add_argument(
        "--rerank-batch",
        type=int,
        default=0,
        help="每次 rerank 請求的文件數上限（0=全部送）；分批後依分數合併",
    )
    parser.add_argument(
        "--rrf-weight-baseline",
        type=float,
        default=1.0,
        help="RRF 中關鍵字 baseline 的權重（embedding 固定 1.0）",
    )
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--batch", type=int, default=BATCH)
    parser.add_argument("--pause", type=float, default=0.0, help="每批之間暫停秒數（免費層限速時用）")
    parser.add_argument("--timeout", type=float, default=240.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    pack = load_domain(args.domain) if args.domain else None
    if args.rewrite and args.rerank_model:
        raise SystemExit("--rewrite 與 --rerank-model 目前不能同時使用")
    if args.rewrite and args.self_test:
        raise SystemExit("--self-test 不支援 --rewrite（需要模型）")

    questions_path = (
        Path(args.questions)
        if args.questions
        else (pack.questions if pack and pack.questions else ROOT / "eval/questions.jsonl")
    )
    db_path = (
        Path(args.db)
        if args.db
        else (pack.db if pack and pack.db else ROOT / "var/council.db")
    )
    questions = load_questions(questions_path)
    case_id = questions[0]["case_id"]
    case = pack.case if pack else json.loads(Path(args.case_file).read_text(encoding="utf-8"))
    conn = db.connect(db_path)
    rows = db.all_case_chunks(conn, case_id)
    if not rows:
        raise SystemExit(f"資料庫沒有 {case_id} 的片段，請先 ingest")

    reranker: Reranker | None = None
    if args.self_test:
        embedder: Embedder = SelfTestEmbedder()
        model_key = "self-test"
        cache_path = ROOT / "var" / "embeddings-self-test.json"
    else:
        host = urllib.parse.urlparse(args.base_url).hostname or ""
        if host.endswith("voyageai.com"):
            api_key = os.environ.get("VOYAGE_API_KEY", "")
        else:
            api_key = (
                os.environ.get("OPENROUTER_API_KEY")
                or os.environ.get("COUNCIL_RAG_API_KEY")
                or os.environ.get("VOYAGE_API_KEY")
                or ""
            )
        if not api_key and host not in {"127.0.0.1", "localhost", "::1"}:
            raise SystemExit(
                "請設定 OPENROUTER_API_KEY／COUNCIL_RAG_API_KEY／VOYAGE_API_KEY"
                "（或先用 --self-test 驗證流程）"
            )
        embedder = OpenAICompatibleEmbedder(
            args.base_url,
            args.model,
            api_key,
            args.dimensions,
            timeout=args.timeout,
            input_type=args.input_type,
        )
        model_key = args.model + (f"@{args.dimensions}" if args.dimensions else "")
        if args.input_type:
            model_key += ":input-type"
        slug = model_key.replace("/", "-").replace(":", "-").replace("@", "-")
        cache_path = ROOT / "var" / f"embeddings-{slug}.json"
        if args.rerank_model:
            reranker = VoyageReranker(
                args.base_url, args.rerank_model, api_key, timeout=args.timeout
            )

    rewriter = None
    rewrite_cache: dict[str, list[str]] = {}
    rewrite_cache_path: Path | None = None
    if args.rewrite:
        try:
            settings = model_settings()
        except ConfigError as exc:
            raise SystemExit(str(exc))
        rewriter = OpenAIClient(
            base_url=settings["base_url"],
            model=settings["model"],
            api_key=settings["api_key"],
            timeout=settings["timeout"],
        )
        rewrite_slug = (
            settings["model"].replace("/", "-").replace(":", "-").replace("@", "-")
        )
        rewrite_cache_path = ROOT / "var" / f"rewrites-{rewrite_slug}.json"
        if rewrite_cache_path.is_file():
            rewrite_cache = json.loads(
                rewrite_cache_path.read_text(encoding="utf-8")
            )

    rerank_cache_path = ROOT / "var" / f"rerank-{args.rerank_model.replace('/', '-')}.json"
    rerank_cache: dict[str, list[int]] = {}
    if reranker and rerank_cache_path.is_file():
        rerank_cache = json.loads(rerank_cache_path.read_text(encoding="utf-8"))

    chunk_vectors = cached_embed(
        embedder,
        [row["original_text"] for row in rows],
        cache_path,
        model_key,
        args.batch,
        args.pause,
        kind="document",
    )
    if rewriter:
        rewrites = {
            q["question_id"]: cached_rewrite(
                rewriter, q["question"], rewrite_cache, rewrite_cache_path
            )
            for q in questions
        }
        sub_texts = [t for q in questions for t in rewrites[q["question_id"]]]
        sub_vectors = cached_embed(
            embedder,
            sub_texts,
            cache_path,
            model_key,
            args.batch,
            args.pause,
            kind="query",
        )
        it = iter(sub_vectors)
        query_vectors = {
            q["question_id"]: [next(it) for _ in rewrites[q["question_id"]]]
            for q in questions
        }
    else:
        rewrites = {q["question_id"]: [q["question"]] for q in questions}
        question_vectors = cached_embed(
            embedder,
            [q["question"] for q in questions],
            cache_path,
            model_key,
            args.batch,
            args.pause,
            kind="query",
        )
        query_vectors = {
            q["question_id"]: [vector] for q, vector in zip(questions, question_vectors)
        }

    methods = ["baseline", "embedding", "hybrid"]
    if reranker:
        methods.append("rerank")
    hits = dict.fromkeys(methods, 0)
    total = 0
    text_by_id = {row["chunk_id"]: row["original_text"] for row in rows}
    print(
        f"case={case_id}  chunks={len(rows)}  model={model_key}  top_k={args.top_k}"
        f"  rrf_w={args.rrf_weight_baseline:g}"
        + (f"  rewrite=on（{sum(len(v) for v in rewrites.values())} 個子查詢）" if rewriter else "")
        + (f"  rerank={args.rerank_model}（{args.rerank_source}）" if reranker else "")
        + "\n"
    )

    for question in questions:
        if question["expected_status"] == "insufficient":
            continue
        gold = question["gold_evidence_sets"]
        qid = question["question_id"]
        queries = rewrites[qid]

        b_ids = rrf(
            [
                [h.chunk_id for h in search(conn, case_id, text, case, args.top_k).hits]
                for text in queries
            ]
        )[: args.top_k]
        b_hit, b_missing = retrieval_hit(gold, b_ids)

        rankings: list[list[str]] = []
        emb_pool: list[str] = []
        for vector in query_vectors[qid]:
            scored = [
                (cosine(vector, chunk_vector), row, ())
                for chunk_vector, row in zip(chunk_vectors, rows)
            ]
            scored.sort(
                key=lambda item: (-item[0], item[1]["meeting_date"] or "", item[1]["chunk_id"])
            )
            selected = diversify(scored, args.top_k)
            rankings.append([row["chunk_id"] for _, row, _ in selected])
            emb_pool.extend(row["chunk_id"] for _, row, _ in scored[: args.rerank_candidates])
        e_ranked = rrf(rankings)
        e_ids = e_ranked[: args.top_k]
        e_hit, e_missing = retrieval_hit(gold, e_ids)

        h_ids = rrf(
            [b_ids, e_ids], weights=[args.rrf_weight_baseline, 1.0]
        )[: args.top_k]
        h_hit, h_missing = retrieval_hit(gold, h_ids)

        r_hit = r_missing = None
        if reranker:
            baseline_ids = [
                h.chunk_id
                for h in search(
                    conn,
                    case_id,
                    question["question"],
                    case,
                    max(args.top_k, args.rerank_candidates),
                ).hits
            ]
            if args.rerank_source == "baseline":
                cids = baseline_ids
            elif args.rerank_source == "embedding":
                cids = list(dict.fromkeys(emb_pool))[: args.rerank_candidates]
            else:
                cids = list(
                    dict.fromkeys(
                        baseline_ids + emb_pool[: args.rerank_candidates]
                    )
                )
            cids = [cid for cid in cids if cid in text_by_id]
            key = hashlib.sha256(
                "\x00".join(
                    [
                        args.rerank_model,
                        str(args.rerank_max_chars),
                        str(args.rerank_batch),
                        question["question"],
                        *cids,
                    ]
                ).encode("utf-8")
            ).hexdigest()
            if key in rerank_cache:
                order = rerank_cache[key]
            else:
                docs = [
                    text_by_id[cid][: args.rerank_max_chars]
                    if args.rerank_max_chars
                    else text_by_id[cid]
                    for cid in cids
                ]
                if args.rerank_batch:
                    pairs: list[tuple[int, float]] = []
                    for start in range(0, len(docs), args.rerank_batch):
                        part = docs[start : start + args.rerank_batch]
                        for i, score in reranker.rerank_scored(
                            question["question"], part
                        ):
                            pairs.append((start + i, score))
                        if args.pause:
                            time.sleep(args.pause)
                    order = [
                        i for i, _ in sorted(pairs, key=lambda p: -p[1])
                    ][: args.top_k]
                else:
                    order = reranker.rerank(
                        question["question"], docs, args.top_k
                    )
                    if args.pause:
                        time.sleep(args.pause)
                rerank_cache[key] = order
                rerank_cache_path.parent.mkdir(parents=True, exist_ok=True)
                rerank_cache_path.write_text(
                    json.dumps(rerank_cache), encoding="utf-8"
                )
            r_ids = [cids[i] for i in order][: args.top_k]
            r_hit, r_missing = retrieval_hit(gold, r_ids)

        total += 1
        hits["baseline"] += b_hit
        hits["embedding"] += e_hit
        hits["hybrid"] += h_hit
        if reranker:
            hits["rerank"] += r_hit

        line = (
            f"{question['question_id']}  baseline={'hit ' if b_hit else 'miss'}  "
            f"embedding={'hit ' if e_hit else 'miss'}  hybrid={'hit ' if h_hit else 'miss'}"
        )
        if reranker:
            line += f"  rerank={'hit ' if r_hit else 'miss'}"
        print(line)
        for name, hit, missing in (
            ("baseline", b_hit, b_missing),
            ("embedding", e_hit, e_missing),
            ("hybrid", h_hit, h_missing),
            ("rerank", r_hit, r_missing),
        ):
            if hit is False:
                print(f"      {name} 缺：{missing}")

    print("")
    width = max(len(m) for m in methods)
    for method in methods:
        print(f"{method.ljust(width)}： {hits[method]}/{total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
