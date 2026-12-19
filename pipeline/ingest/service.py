"""匯入流程：驗證 → 切段 → chunks.jsonl → SQLite，可重跑。"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from council_rag import db
from council_rag.config import CHUNKS_PATH, ROOT
from council_rag.contracts import CHUNK_FIELDS, ContractError
from council_rag.models import Document
from council_rag.text import NORMALIZATION_VERSION
from pipeline.ingest.adapters import bill_text, load_bill, note_text, transcript_turns
from pipeline.ingest.chunker import CHUNKER_VERSION, chunk_bill, chunk_plain, chunk_transcript
from pipeline.ingest.manifest import load_manifest, verify_raw_file


@dataclass
class IngestStats:
    documents_total: int = 0
    ingested: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    chunks_inserted: int = 0
    errors: list[dict] = field(default_factory=list)
    manifest_sha256: str = ""

    def to_dict(self) -> dict:
        return {
            "documents": {
                "total": self.documents_total,
                "ingested": self.ingested,
                "updated": self.updated,
                "skipped": self.skipped,
                "failed": self.failed,
            },
            "chunks_inserted": self.chunks_inserted,
            "manifest_sha256": self.manifest_sha256,
            "errors": self.errors,
        }


def manifest_sha256(manifest: dict) -> str:
    canonical = json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _chunks_hash(records: list[dict]) -> str:
    lines = [
        json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for r in records
    ]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _document(raw: dict, case_id: str) -> Document:
    return Document(
        doc_id=raw["doc_id"],
        case_id=case_id,
        meeting_id=raw["meeting_id"],
        meeting_date=raw["meeting_date"],
        title=raw["title"],
        doc_type=raw["doc_type"],
        source_url=raw["source_url"],
        retrieved_at=raw["retrieved_at"],
        source_revision=raw["source_revision"],
        sha256=raw["sha256"],
        attribution=raw["attribution"],
        raw_file=raw["raw_file"],
    )


def ingest_manifest(
    manifest_path: Path,
    db_path: Path,
    dry_run: bool = False,
    root: Path | None = None,
    chunks_out: Path | None = None,
) -> IngestStats:
    root = root or ROOT
    chunks_out = chunks_out or CHUNKS_PATH
    manifest = load_manifest(manifest_path)
    case_id = manifest["case_id"]
    stats = IngestStats(
        documents_total=len(manifest["documents"]),
        manifest_sha256=manifest_sha256(manifest),
    )
    conn = db.connect(db_path)
    db.init_schema(conn)
    try:
        for raw in manifest["documents"]:
            try:
                path = verify_raw_file(raw, root)
                doc = _document(raw, case_id)
                if doc.doc_type == "transcript":
                    chunks = chunk_transcript(doc, transcript_turns(path))
                elif doc.doc_type == "bill":
                    chunks = chunk_bill(doc, bill_text(load_bill(path)))
                elif doc.doc_type == "other":
                    chunks = chunk_plain(
                        doc, note_text(json.loads(path.read_text(encoding="utf-8")))
                    )
                else:
                    raise ContractError(f"doc_type {doc.doc_type} 尚不支援匯入")

                records = [c.to_record() for c in chunks]
                new_hash = _chunks_hash(records)
                existing_doc = db.get_document(conn, doc.doc_id)
                existing_rows = db.chunks_for_doc(conn, doc.doc_id)
                old_hash = (
                    _chunks_hash(
                        [{k: row[k] for k in CHUNK_FIELDS} for row in existing_rows]
                    )
                    if existing_rows
                    else None
                )
                if (
                    existing_doc
                    and existing_doc["sha256"] == doc.sha256
                    and old_hash == new_hash
                ):
                    stats.skipped += 1
                    continue

                if not dry_run:
                    with conn:
                        db.upsert_document(conn, doc)
                        db.replace_chunks(conn, doc.doc_id, chunks)
                if existing_doc:
                    stats.updated += 1
                else:
                    stats.ingested += 1
                stats.chunks_inserted += len(chunks)
            except (ContractError, OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
                stats.failed += 1
                stats.errors.append(
                    {"doc_id": raw.get("doc_id") if isinstance(raw, dict) else None,
                     "message": str(exc)}
                )

        if not dry_run:
            db.set_meta(conn, "manifest_sha256", stats.manifest_sha256)
            db.set_meta(conn, "chunker_version", CHUNKER_VERSION)
            db.set_meta(conn, "normalization_version", NORMALIZATION_VERSION)
            conn.commit()
            export_chunks(conn, case_id, chunks_out)
    finally:
        conn.close()
    return stats


def export_chunks(conn, case_id: str, out_path: Path = CHUNKS_PATH) -> Path:
    """把本案片段以固定格式寫回 chunks.jsonl（原子寫入）。"""
    rows = db.all_case_chunks(conn, case_id)
    lines = [
        json.dumps(
            {k: row[k] for k in CHUNK_FIELDS}, ensure_ascii=False, sort_keys=True
        )
        for row in rows
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".jsonl.tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    os.replace(tmp, out_path)
    return out_path
