"""SQLite 存取層（schema 見實作規格第 4 節）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from council_rag.models import Chunk, Document

SCHEMA_VERSION = "1"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
  doc_id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL,
  meeting_id TEXT,
  meeting_date TEXT,
  title TEXT NOT NULL,
  doc_type TEXT NOT NULL,
  source_url TEXT,
  retrieved_at TEXT,
  source_revision TEXT,
  sha256 TEXT NOT NULL,
  attribution TEXT,
  raw_file TEXT
);

CREATE TABLE IF NOT EXISTS chunks (
  chunk_id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL REFERENCES documents(doc_id),
  meeting_id TEXT,
  meeting_date TEXT,
  speaker TEXT,
  turn_start INTEGER NOT NULL,
  turn_end INTEGER NOT NULL,
  source_page TEXT,
  printed_page TEXT,
  original_text TEXT NOT NULL,
  search_text TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_chunks_meeting ON chunks(meeting_id, meeting_date);
CREATE INDEX IF NOT EXISTS idx_documents_case ON documents(case_id);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
        (SCHEMA_VERSION,),
    )
    conn.commit()


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def upsert_document(conn: sqlite3.Connection, doc: Document) -> None:
    conn.execute(
        """
        INSERT INTO documents(doc_id, case_id, meeting_id, meeting_date, title, doc_type,
                              source_url, retrieved_at, source_revision, sha256, attribution, raw_file)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(doc_id) DO UPDATE SET
          case_id = excluded.case_id, meeting_id = excluded.meeting_id,
          meeting_date = excluded.meeting_date, title = excluded.title,
          doc_type = excluded.doc_type, source_url = excluded.source_url,
          retrieved_at = excluded.retrieved_at, source_revision = excluded.source_revision,
          sha256 = excluded.sha256, attribution = excluded.attribution,
          raw_file = excluded.raw_file
        """,
        (
            doc.doc_id, doc.case_id, doc.meeting_id, doc.meeting_date, doc.title,
            doc.doc_type, doc.source_url, doc.retrieved_at, doc.source_revision,
            doc.sha256, doc.attribution, doc.raw_file,
        ),
    )


def replace_chunks(conn: sqlite3.Connection, doc_id: str, chunks: list[Chunk]) -> None:
    conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
    conn.executemany(
        """
        INSERT INTO chunks(chunk_id, doc_id, meeting_id, meeting_date, speaker,
                           turn_start, turn_end, source_page, printed_page,
                           original_text, search_text)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                c.chunk_id, c.doc_id, c.meeting_id, c.meeting_date, c.speaker,
                c.turn_start, c.turn_end, c.source_page, c.printed_page,
                c.original_text, c.search_text,
            )
            for c in chunks
        ],
    )


def get_document(conn: sqlite3.Connection, doc_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()


def chunks_for_doc(conn: sqlite3.Connection, doc_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM chunks WHERE doc_id = ? ORDER BY chunk_id", (doc_id,)
    ).fetchall()


def list_cases(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT case_id FROM documents ORDER BY case_id"
    ).fetchall()
    return [r["case_id"] for r in rows]


def case_exists(conn: sqlite3.Connection, case_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM documents WHERE case_id = ? LIMIT 1", (case_id,)
        ).fetchone()
        is not None
    )


def case_documents(conn: sqlite3.Connection, case_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM documents WHERE case_id = ? ORDER BY meeting_date, doc_id",
        (case_id,),
    ).fetchall()


def candidate_chunks(
    conn: sqlite3.Connection,
    case_id: str,
    terms: list[str],
    filters=None,
) -> list[sqlite3.Row]:
    if not terms:
        return []
    where = [
        "d.case_id = ?",
        "(" + " OR ".join("instr(c.search_text, ?) > 0" for _ in terms) + ")",
    ]
    params: list = [case_id, *terms]
    if filters is not None:
        if filters.doc_types:
            marks = ",".join("?" for _ in filters.doc_types)
            where.append(f"d.doc_type IN ({marks})")
            params.extend(filters.doc_types)
        if filters.date_from:
            where.append("c.meeting_date >= ?")
            params.append(filters.date_from)
        if filters.date_to:
            where.append("c.meeting_date <= ?")
            params.append(filters.date_to)
        if filters.speaker:
            where.append("c.speaker = ?")
            params.append(filters.speaker)
    sql = f"""
        SELECT c.*, d.case_id, d.doc_type, d.source_url
        FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id
        WHERE {" AND ".join(where)}
    """
    return conn.execute(sql, params).fetchall()


def chunks_by_ids(
    conn: sqlite3.Connection, chunk_ids: list[str]
) -> dict[str, sqlite3.Row]:
    if not chunk_ids:
        return {}
    marks = ",".join("?" for _ in chunk_ids)
    rows = conn.execute(
        f"""
        SELECT c.*, d.case_id, d.doc_type, d.source_url
        FROM chunks c JOIN documents d ON d.doc_id = c.doc_id
        WHERE c.chunk_id IN ({marks})
        """,
        chunk_ids,
    ).fetchall()
    return {r["chunk_id"]: r for r in rows}


def turn_chunk_ids(
    conn: sqlite3.Connection, doc_id: str, turn_start: int, turn_end: int
) -> list[str]:
    """同一文件、同一發言輪次的所有切段 ID（長發言可能被切成多段）。"""
    rows = conn.execute(
        """
        SELECT chunk_id FROM chunks
        WHERE doc_id = ? AND turn_start = ? AND turn_end = ?
        ORDER BY chunk_id
        """,
        (doc_id, turn_start, turn_end),
    ).fetchall()
    return [r["chunk_id"] for r in rows]


def case_speakers(conn: sqlite3.Connection, case_id: str) -> list[str]:
    """本案所有發言者姓名（去重），供人名詞表使用。"""
    rows = conn.execute(
        """
        SELECT DISTINCT c.speaker FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id
        WHERE d.case_id = ? AND c.speaker IS NOT NULL AND c.speaker != ''
        ORDER BY c.speaker
        """,
        (case_id,),
    ).fetchall()
    return [r["speaker"] for r in rows]


def case_chunk_count(conn: sqlite3.Connection, case_id: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS n FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id WHERE d.case_id = ?
        """,
        (case_id,),
    ).fetchone()
    return row["n"]


def all_case_chunks(conn: sqlite3.Connection, case_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT c.* FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id
        WHERE d.case_id = ?
        ORDER BY c.meeting_date, c.doc_id, c.turn_start, c.chunk_id
        """,
        (case_id,),
    ).fetchall()
