# 第 6 章 索引與儲存

> 對應大綱 6.1–6.4。索引決定「找得多快、能怎麼篩選」，儲存決定「原文與 metadata 怎麼留、版本怎麼追」。
> 很多專案一開始就急著架向量資料庫，但小到中等規模的語料，往往單檔 SQLite 就已夠快、夠穩、也最好重現。

## 6.1 倒排索引 vs 向量索引

檢索系統底層常見兩類索引結構，對應兩種不同的比對問題。

### 倒排索引（inverted index）

給定一個詞，立刻查出「哪些文件包含這個詞」以及出現位置與次數：

```
"通學步道" → [chunk_0009 (tf=2), chunk_0010 (tf=1), chunk_0039 (tf=1)]
"乙8號"    → [bill_943ab693:t0000-0000 (tf=1)]
```

- **擅長**：精確詞、人名、案號、地點、BM25 評分與布林過濾。
- **挑戰**：中文沒有天然空白分詞，需要外掛分詞器或改用 n-gram／子字串索引（如 SQLite FTS5 trigram）。

### 向量索引（vector index）

給定一個查詢向量，在數十萬到數億個高維向量裡找餘弦相似度最高的 Top-k：

| 結構 | 原理 | 特性 |
|---|---|---|
| **Flat（暴力掃描）** | 逐一算內積／餘弦 | 100% 精確、零建表成本；萬筆以內毫秒級 |
| **IVF（倒排檔）** | 先聚類（k-means），查詢只掃最近的幾個群 | 記憶體省、查詢快，但需先訓練聚類中心 |
| **HNSW（階層可導航小世界圖）** | 建立多層近鄰圖，從頂層快速逼近目標 | 召回率高、查詢快，但記憶體佔用大、寫入慢 |

IVF 與 HNSW 都屬於**近似最近鄰（ANN, approximate nearest neighbor）**：犧牲極小比例的精確度，換取大語料下的低延遲。語料只有幾百到幾萬片段時，Flat 掃描完全不會是瓶頸。

## 6.2 向量資料庫的取捨

選儲存層不要先問「哪套最流行」，而要先問「語料多大、要不要做 metadata 過濾、要不要多機協作」。

| 方案 | 形態 | 強項 | 代價 |
|---|---|---|---|
| **SQLite** | 嵌入式單檔（標準庫內建） | 零依賴、交易安全、容易備份與 clean-room 重建、原生 SQL 篩選 | 大規模 ANN 需額外擴充（如 `sqlite-vec`） |
| **FAISS** | C++/Python 函式庫 | 向量檢索極快、支援 IVF/PQ/HNSW | 只管向量不管 metadata 與原文，需自己對照 ID |
| **Chroma** | 輕量本地／服務式 | 原型開發快、API 簡單 | 多一層外部依賴與升級成本 |
| **pgvector** | PostgreSQL 擴充 | 向量與關聯式 metadata 放同一筆交易、適合既有後端 | 需要維運 PostgreSQL 服務 |
| **Milvus / Qdrant** | 獨立向量資料庫服務 | 分散式、高併發、豐富過濾與混合檢索 | 基礎設施與維運複雜度最高 |

本專案在母規格第 3 節明確寫下：**不把向量資料庫列為必要依賴**。原因是 v0.1 只需要本機 CLI 可重現、零執行期第三方依賴，任何機器拉下 repo 就能重建索引。

## 6.3 「最小可行」原則：小語料用硬碟掃描就夠

工程上常見的過度設計，是語料只有 500 個片段就起 Docker、開向量資料庫、配同步管線。

看本專案的實際規模：

| 語料 | 文件數 | 片段數 | SQLite 檔案大小 | 檢索方式 |
|---|---|---|---|---|
| 單案（松林國小 `hsq-songlin`） | 5 | 504 | < 1 MB | SQLite `instr(search_text, ?)` |
| 2024 年度（`hsq-2024`） | 1,883 | 5,143 | 約 13 MB | SQLite `instr(search_text, ?)` |

在 504 到 5,143 個片段的尺度下，`instr()` 掃表加上 Python 端計分只需要幾十毫秒；而且不用維護獨立分詞器，也不會因為分詞切錯而漏掉「文林街」「乙8號」這種精確子字串。

何時才該升級索引？不是靠感覺，而是靠量測：
- 單次查詢延遲開始超過數百毫秒（例如片段數超過數萬～十萬）。
- 開始需要億級詞彙匹配或線上多用戶高併發。
- Embedding 評測在凍結題本上真的勝過關鍵字 baseline，需要常駐向量查詢。

## 6.4 Schema 設計：documents / chunks / metadata / 版本

好的儲存 schema 要同時做到四件事：**原文與索引分離**、**來源可追溯**、**重跑冪等**、**版本可追蹤**。

本專案的 `council_rag/db.py` 只用三張表：

```sql
CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);  -- schema_version, chunker_version, normalization_version, manifest_sha256

CREATE TABLE documents (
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

CREATE TABLE chunks (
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
```

幾個看似細微、實際上救過很多次命的設計點：

1. **`meta` 表存版本與雜湊**：`schema_version`、`chunker_version`（已從 `chunk-v1` 演進到 `chunk-v3`）、`normalization_version`、`manifest_sha256`。評測報告直接從這張表讀取設定快照，避免「以為跑的是新版切段，其實 DB 還是舊的」。
2. **`original_text` 與 `search_text` 分欄**：`chunk-v2` 把發言者姓名併入 `search_text`、`chunk-v3` 把文件標題併入 `search_text`，都不曾汙染呈現給使用者與引用的 `original_text`。
3. **外鍵與原子替換**：`PRAGMA foreign_keys = ON`，重匯同一份文件時用 `replace_chunks()` 先刪該 `doc_id` 舊片段再批次寫入，確保相同 manifest 重跑結果完全一致。
4. **單一主鍵的邊界（決策 D7）**：因為 `documents.doc_id` 是主鍵，同一份文件不能在同一個 DB 裡同時屬於兩個 `case_id`。所以擴充到 2024 年度語料時，專案刻意使用獨立資料庫 `var/council-2024.db`（由 Domain Pack 的 `db` 欄位指定），而不是硬改複合主鍵破壞單案契約。
5. **三個次要索引**：`idx_chunks_doc(doc_id)`、`idx_chunks_meeting(meeting_id, meeting_date)`、`idx_documents_case(case_id)`，支撐範圍過濾與引用回查（`chunks_by_ids()`）。

## 6.5 作法改進

1. **導入 SQLite FTS5（trigram tokenizer）**：當年度語料再擴張到跨屆（數萬～十萬片段）時，可用內建的 FTS5 取代全表 `instr()` 掃描，仍維持零外部依賴。
2. **向量就地存進 SQLite**：若未來正式啟用混合檢索，可把快取的 JSON 向量（`var/embeddings-*.json`）改成 SQLite BLOB 欄位或 `sqlite-vec` 虛擬表，讓向量與 `case_id`、`meeting_date` 在同一個查詢裡過濾。
3. **多對多文件與案件關聯**：若需要跨多個議題共用同一份逐字稿而不重複儲存，可把 `case_id` 從 `documents` 拆出成 `case_documents(case_id, doc_id)` 關聯表，並升 `schema_version`。
4. **Schema 遷移腳本**：目前 `SCHEMA_VERSION = "1"`；一旦改表結構，需提供明確的遷移或重建檢查，避免舊 DB 被靜默沿用。

## 本章重點

- 倒排索引擅長精確詞與過濾，向量索引（Flat / IVF / HNSW）擅長語意近鄰；兩者各有所長。
- 向量資料庫不是 RAG 的必要前提；數百到數千片段用單檔 SQLite＋暴力掃描最簡單、最快、也最好重現。
- Schema 設計要守住四件事：原文與索引分欄、完整來源 metadata、版本寫進 `meta` 表、重匯冪等。
- 主鍵設計會決定資料隔離方式；本專案因 `doc_id` 為單一主鍵，年度語料改以獨立 DB 隔離（決策 D7）。

## 練習

1. 打開 `council_rag/db.py`，查看 `candidate_chunks()` 與 `replace_chunks()`，說明如果匯入途中單一文件解析失敗，為什麼不會破壞其他已匯入文件的片段。
2. 比較 `var/council.db`（單案 504 片段）與 `var/council-2024.db`（年度 5,143 片段）的查詢時間，估算大約多少片段後 `instr()` 會需要換成 FTS5。
3. 假設要把 `case_id` 改成「一份逐字稿可同時歸屬多個案件」，寫出新的 SQL schema 與遷移時必須更新的 `council_rag/db.py` 函式清單。

<details>
<summary>參考解答</summary>

1. **單一文件失敗為何不破壞其他已匯入文件**：
   - `replace_chunks(conn, doc_id, chunks)` 只針對單一 `doc_id` 執行 `DELETE FROM chunks WHERE doc_id = ?` 再寫入該份文件的新片段，且 `ingest` 以「每份文件」為獨立單位做 sha256 驗證、解析、切段與寫庫；驗證或解析失敗的文件會在呼叫 `upsert_document()` / `replace_chunks()` 前就被攔下並記錄到 `stats.errors`，完全不會觸碰到其他已成功文件的資料。
2. **`instr()` 效能與升級 FTS5 的臨界點**：
   - 實測 504 片段約數毫秒、5,143 片段（13 MB）約數十毫秒，體感皆為即時。
   - `instr()` 是線性掃表，複雜度約 $O(N \times T)$（片段數 × 查詢詞數，最多 40 詞）；通常當單一查詢範圍達 **3 萬～10 萬片段**（單次查詢開始超過 200–500 ms）或需要多併發線上服務時，才值得升級到 SQLite FTS5 trigram 索引。
3. **改為多對多 `case_id` 的 SQL schema 與受影響函式**：
   - Schema：從 `documents` 移除 `case_id` 欄位，改新增關聯表：
     ```sql
     CREATE TABLE case_documents (
       case_id TEXT NOT NULL,
       doc_id TEXT NOT NULL REFERENCES documents(doc_id),
       PRIMARY KEY (case_id, doc_id)
     );
     CREATE INDEX idx_case_documents_case ON case_documents(case_id);
     ```
   - `council_rag/db.py` 需更新：`SCHEMA_VERSION` 升至 `"2"`、`upsert_document()`（改同時寫 `case_documents`）、`list_cases()`、`case_exists()`、`case_documents()`、`candidate_chunks()`、`chunks_by_ids()`、`case_speakers()`、`case_chunk_count()`、`all_case_chunks()` 全部改為 `JOIN case_documents`。

</details>
