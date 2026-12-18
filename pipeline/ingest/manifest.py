"""manifest 讀取、驗證與原始檔雜湊檢查。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from council_rag.contracts import ContractError, validate_manifest


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(path: Path) -> dict:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"找不到 manifest：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ContractError(f"manifest 不是合法 JSON：{exc}") from exc
    errors = validate_manifest(manifest)
    if errors:
        raise ContractError("manifest 驗證失敗：" + "；".join(errors))
    return manifest


def verify_raw_file(doc: dict, root: Path) -> Path:
    """確認 raw_file 存在且 sha256 與 manifest 一致。"""
    raw = doc.get("raw_file")
    if not raw:
        raise ContractError(f"{doc['doc_id']} 缺少 raw_file")
    path = root / raw
    if not path.is_file():
        raise ContractError(f"{doc['doc_id']} 原始檔不存在：{raw}")
    actual = sha256_of(path)
    if actual != doc["sha256"]:
        raise ContractError(
            f"{doc['doc_id']} sha256 不符（manifest {doc['sha256'][:12]}…，實際 {actual[:12]}…）"
        )
    return path
