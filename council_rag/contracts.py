"""資料契約驗證：manifest、chunk、模型答案。"""

from __future__ import annotations

import re

DOC_REQUIRED = (
    "doc_id",
    "meeting_id",
    "meeting_date",
    "title",
    "doc_type",
    "source_url",
    "retrieved_at",
    "source_revision",
    "sha256",
    "attribution",
    "raw_file",
)

CHUNK_FIELDS = (
    "chunk_id",
    "doc_id",
    "meeting_id",
    "meeting_date",
    "speaker",
    "turn_start",
    "turn_end",
    "source_page",
    "printed_page",
    "original_text",
    "search_text",
)

DOC_TYPES = {"transcript", "minutes", "bill", "other"}
CLAIM_TYPES = {"proposal", "agency_response", "formal_decision"}
ANSWER_STATUSES = {"answered", "partial", "insufficient"}

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DOC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class ContractError(ValueError):
    """資料或輸出違反凍結的契約。"""


def validate_manifest(manifest: dict) -> list[str]:
    errors: list[str] = []
    for key in ("manifest_version", "case_id", "case_name", "documents"):
        if key not in manifest:
            errors.append(f"manifest 缺少 {key}")
    if manifest.get("manifest_version") != 1:
        errors.append("manifest_version 必須是 1")
    documents = manifest.get("documents")
    if not isinstance(documents, list) or not documents:
        return errors + ["documents 必須是非空陣列"]

    seen: set[str] = set()
    for i, doc in enumerate(documents):
        where = f"documents[{i}]"
        if not isinstance(doc, dict):
            errors.append(f"{where} 不是物件")
            continue
        for key in DOC_REQUIRED:
            if key not in doc:
                errors.append(f"{where} 缺少 {key}")
        doc_id = doc.get("doc_id")
        if not doc_id or not _DOC_ID.match(str(doc_id)):
            errors.append(f"{where} doc_id 格式錯誤：{doc_id!r}")
        elif doc_id in seen:
            errors.append(f"{where} doc_id 重複：{doc_id}")
        else:
            seen.add(doc_id)
        if doc.get("doc_type") not in DOC_TYPES:
            errors.append(f"{where} doc_type 不合法：{doc.get('doc_type')!r}")
        sha = doc.get("sha256")
        if not sha or not _SHA256.match(str(sha)):
            errors.append(f"{where} sha256 格式錯誤")
        date = doc.get("meeting_date")
        if date is not None and not _DATE.match(str(date)):
            errors.append(f"{where} meeting_date 格式錯誤：{date!r}")
    return errors


def validate_chunk_record(chunk: dict) -> list[str]:
    errors: list[str] = []
    keys = set(chunk)
    expected = set(CHUNK_FIELDS)
    for missing in sorted(expected - keys):
        errors.append(f"chunk 缺少 {missing}")
    for extra in sorted(keys - expected):
        errors.append(f"chunk 有未定義欄位 {extra}")
    if not isinstance(chunk.get("original_text"), str) or not chunk.get("original_text"):
        errors.append("original_text 不得為空")
    return errors


def validate_answer(raw: dict, claim_types: set[str] | tuple[str, ...] = CLAIM_TYPES) -> list[str]:
    """V1：模型輸出的結構。claim_types 可由 Domain Pack 覆寫。"""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ["答案不是 JSON 物件"]
    if raw.get("status") not in ANSWER_STATUSES:
        errors.append(f"status 不合法：{raw.get('status')!r}")
    claims = raw.get("claims")
    if not isinstance(claims, list):
        return errors + ["claims 必須是陣列"]
    for i, claim in enumerate(claims):
        if not isinstance(claim, dict):
            errors.append(f"claims[{i}] 不是物件")
            continue
        if claim.get("type") not in claim_types:
            errors.append(f"claims[{i}].type 不合法：{claim.get('type')!r}")
        if not isinstance(claim.get("text"), str) or not claim.get("text", "").strip():
            errors.append(f"claims[{i}].text 不得為空")
        ids = claim.get("citation_ids")
        if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
            errors.append(f"claims[{i}].citation_ids 必須是字串陣列")
    missing = raw.get("missing", [])
    if not isinstance(missing, list) or not all(isinstance(x, str) for x in missing):
        errors.append("missing 必須是字串陣列")
    return errors
