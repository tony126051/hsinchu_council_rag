#!/usr/bin/env bash
# 短 demo：ingest → search →（有模型設定時）ask
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"
DB="${DB:-var/demo.db}"
rm -f "$DB"

echo "== ingest =="
"$PYTHON" -m council_rag --db "$DB" ingest --manifest data/manifest.json

echo
echo "== search：松林國小 通學步道 施工 =="
"$PYTHON" -m council_rag --db "$DB" search --case hsq-songlin --top-k 5 "松林國小 通學步道 施工"

echo
if [[ -n "${COUNCIL_RAG_BASE_URL:-}" && -n "${COUNCIL_RAG_MODEL:-}" ]]; then
  echo "== ask：跨場問題 =="
  "$PYTHON" -m council_rag --db "$DB" ask --case hsq-songlin \
    "松林國小周邊通學步道，從 2024 到 2025 發生了什麼？"
else
  echo "（未設定 COUNCIL_RAG_BASE_URL／COUNCIL_RAG_MODEL，跳過 ask；檢索驗收仍可執行）"
fi
