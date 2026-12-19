#!/usr/bin/env python3
"""比較關鍵字 baseline 與 embedding 檢索（同一組 10 題）。

真的跑 embedding（任何 OpenAI-compatible embeddings endpoint）：
    export OPENROUTER_API_KEY=...          # 雲端服務才需要
    .venv/bin/python scripts/compare_retrievers.py \
        --base-url https://openrouter.ai/api/v1 \
        --model nvidia/nemotron-3.5-embed-8b

    # Voyage AI（雲端；金鑰放 COUNCIL_RAG_API_KEY，勿加 --dimensions）：
    .venv/bin/python scripts/compare_retrievers.py \
        --base-url https://api.voyageai.com/v1 \
        --model voyage-4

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
from eval.metrics import retrieval_hit  # noqa: E402
from eval.runner import load_questions  # noqa: E402
from pipeline.retrieval.diversify import diversify  # noqa: E402
from pipeline.retrieval.search import search  # noqa: E402

BATCH = 32


class Embedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


class OpenAICompatibleEmbedder(Embedder):
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        dimensions: int | None = None,
        timeout: float = 240.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.dimensions = dimensions
        self.timeout = timeout

    def _post(self, texts: list[str]) -> list[list[float]]:
        # 不送 encoding_format：OpenAI-compatible 服務預設就是 float，
        # 但 Voyage 只接受 null/base64，送 "float" 會被 400 拒絕。
        payload: dict = {"model": self.model, "input": texts}
        if self.dimensions:
            payload["dimensions"] = self.dimensions
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/embeddings",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        for attempt in range(6):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                if exc.code == 429 and attempt < 5:
                    retry_after = (exc.headers or {}).get("Retry-After")
                    wait = float(retry_after) if retry_after else min(60, 15 * (attempt + 1))
                    time.sleep(wait)
                    continue
                raise SystemExit(f"embedding 失敗：HTTP {exc.code}：{detail}")
            except (urllib.error.URLError, TimeoutError) as exc:
                raise SystemExit(f"embedding 服務連線失敗：{exc}")
        data = sorted(body["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in data]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._post(texts)


class SelfTestEmbedder(Embedder):
    """確定性的字元 n-gram 雜湊向量：只驗證流程，不代表語意檢索品質。"""

    DIM = 256

    def embed(self, texts: list[str]) -> list[list[float]]:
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


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def cached_embed(
    embedder: Embedder,
    texts: list[str],
    cache_path: Path,
    model_key: str,
    batch: int = BATCH,
    pause: float = 0.0,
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
        print(f"取得 {len(todo)} 筆 embedding（{len(texts) - len(todo)} 筆來自快取）…", file=sys.stderr)
    for i in range(0, len(todo), batch):
        if i and pause:
            time.sleep(pause)
        part = todo[i : i + batch]
        vectors = embedder.embed([t for _, t in part])
        for (key, _), vector in zip(part, vectors):
            cache[key] = vector
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache), encoding="utf-8")
        print(f"  {min(i + batch, len(todo))}/{len(todo)}", file=sys.stderr)
    return [cache[key] for key in keys]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--db", default="var/council.db")
    parser.add_argument("--case-file", default="data/case.json")
    parser.add_argument("--base-url", default="https://openrouter.ai/api/v1")
    parser.add_argument("--model", default="nvidia/nemotron-3.5-embed-8b")
    parser.add_argument("--dimensions", type=int, default=None)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--batch", type=int, default=BATCH)
    parser.add_argument("--pause", type=float, default=0.0, help="每批之間暫停秒數（免費層限速時用）")
    parser.add_argument("--timeout", type=float, default=240.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    questions = load_questions(Path(args.questions))
    case_id = questions[0]["case_id"]
    case = json.loads(Path(args.case_file).read_text(encoding="utf-8"))
    conn = db.connect(Path(args.db))
    rows = db.all_case_chunks(conn, case_id)
    if not rows:
        raise SystemExit(f"資料庫沒有 {case_id} 的片段，請先 ingest")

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
            args.base_url, args.model, api_key, args.dimensions, timeout=args.timeout
        )
        model_key = args.model + (f"@{args.dimensions}" if args.dimensions else "")
        slug = model_key.replace("/", "-").replace(":", "-").replace("@", "-")
        cache_path = ROOT / "var" / f"embeddings-{slug}.json"

    chunk_vectors = cached_embed(
        embedder,
        [row["original_text"] for row in rows],
        cache_path,
        model_key,
        args.batch,
        args.pause,
    )
    question_vectors = cached_embed(
        embedder,
        [q["question"] for q in questions],
        cache_path,
        model_key,
        args.batch,
        args.pause,
    )

    print(f"case={case_id}  chunks={len(rows)}  model={model_key}  top_k={args.top_k}\n")
    base_hits = emb_hits = total = 0
    for question, vector in zip(questions, question_vectors):
        if question["expected_status"] == "insufficient":
            continue
        baseline = search(conn, case_id, question["question"], case, args.top_k)
        b_hit, b_missing = retrieval_hit(
            question["gold_evidence_sets"], [h.chunk_id for h in baseline.hits]
        )
        scored = [
            (cosine(vector, chunk_vector), row, ())
            for chunk_vector, row in zip(chunk_vectors, rows)
        ]
        scored.sort(key=lambda item: (-item[0], item[1]["meeting_date"] or "", item[1]["chunk_id"]))
        selected = diversify(scored, args.top_k)
        e_hit, e_missing = retrieval_hit(
            question["gold_evidence_sets"], [row["chunk_id"] for _, row, _ in selected]
        )
        total += 1
        base_hits += b_hit
        emb_hits += e_hit
        print(
            f"{question['question_id']}  baseline={'hit ' if b_hit else 'miss'}  "
            f"embedding={'hit ' if e_hit else 'miss'}"
        )
        if not b_hit:
            print(f"      baseline 缺：{b_missing}")
        if not e_hit:
            print(f"      embedding 缺：{e_missing}")
    print(f"\nbaseline： {base_hits}/{total}")
    print(f"embedding：{emb_hits}/{total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
