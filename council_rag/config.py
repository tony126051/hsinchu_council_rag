"""路徑與環境設定。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "var" / "council.db"
CHUNKS_PATH = ROOT / "data" / "chunks.jsonl"


class ConfigError(RuntimeError):
    """缺少或錯誤的設定。"""


def resolve_db(value: str | None) -> Path:
    return Path(value) if value else DEFAULT_DB


def model_settings() -> dict:
    """本機 OpenAI-compatible 模型設定（全部來自環境變數）。"""
    base_url = os.environ.get("COUNCIL_RAG_BASE_URL")
    model = os.environ.get("COUNCIL_RAG_MODEL")
    if not base_url or not model:
        raise ConfigError("請設定 COUNCIL_RAG_BASE_URL 與 COUNCIL_RAG_MODEL")
    return {
        "base_url": base_url.rstrip("/"),
        "model": model,
        "api_key": os.environ.get("COUNCIL_RAG_API_KEY", ""),
        "timeout": float(os.environ.get("COUNCIL_RAG_TIMEOUT", "600")),
    }
