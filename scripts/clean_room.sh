#!/usr/bin/env bash
# 乾淨環境重建：複製必要檔案到暫存目錄，測跑、ingest、retrieval 評測。
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/council-rag-clean.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
echo "clean room: $WORK"

cp -r "$SRC"/council_rag "$SRC"/pipeline "$SRC"/eval "$SRC"/tests "$WORK"/
cp "$SRC"/pyproject.toml "$WORK"/
mkdir -p "$WORK/data/raw"
cp -r "$SRC"/data/raw/hsq-songlin "$WORK/data/raw/"
cp "$SRC"/data/manifest.json "$SRC"/data/case.json "$WORK/data/"

cd "$WORK"
if command -v uv >/dev/null 2>&1; then
  uv venv .venv >/dev/null
  uv pip install --python .venv/bin/python -q pytest
else
  python3 -m venv .venv
  .venv/bin/python -m pip install -q pytest
fi

echo "== pytest =="
.venv/bin/python -m pytest -q

echo
echo "== ingest（全新 DB 與 chunks.jsonl） =="
.venv/bin/python -m council_rag ingest --manifest data/manifest.json

echo
echo "== eval（retrieval） =="
.venv/bin/python -m council_rag eval --set eval/questions.jsonl --mode retrieval --out reports

echo
echo "clean-room OK"
