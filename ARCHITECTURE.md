# 系統架構（v0.1）

依據：`hsinchu-council-rag-spec-v0.1.md`（母規格）、`hsinchu-council-rag-impl-spec-v0.1.md`（實作規格）。
v0.1 是本機單一程序 CLI，不是服務，也不是多 Agent 系統。
2026-12-19 增補：模型 endpoint 可為本機或雲端（OpenAI-compatible）；場景設定由 Domain Pack（`domains/<id>/domain.json`）提供。

## 1. 資料流總覽

```
                     ┌─────────────────────────────────┐
                     │ 來源（外部、唯讀）                │
                     │ HF tw-cc-data / 新竹縣議會網站    │
                     └───────────────┬─────────────────┘
                                     │ 人工下載原始快照
                                     ▼
┌──────────────────────── 本機 CLI 程序 ───────────────────────────┐
│                                                                  │
│  data/raw/* ──► [ingest]                                          │
│                  ├─ manifest 驗證（sha256、欄位、ID）              │
│                  ├─ adapter ──► Turn[]（發言者、原文、頁碼）       │
│                  ├─ chunker ──► Chunk[]（發言／議程為單位）        │
│                  └─ normalize ──► search_text（只給索引）          │
│                         │                                        │
│                         ├──► data/chunks.jsonl（可重現匯出）       │
│                         └──► SQLite var/council.db（原文＋索引）   │
│                                        │                         │
│  問題 ──► [search] ◄──────────────────┘                           │
│              ├─ terms：受保護詞（校名/地點/案號）＋ CJK n-gram      │
│              ├─ 候選（instr）→ 評分 → 決定性排序                   │
│              └─ diversify：跨場覆蓋，不讓單一場塞滿                │
│                    │ Top-k 證據（ID、原文、日期、來源）             │
│                    ▼                                             │
│              [ask] ──► prompt builder ──► 模型 endpoint              │
│                    │                    （OpenAI-compatible，        │
│                    │                      本機或雲端）               │
│                    │◄────────────────── 原始 JSON                 │
│                    ├─ validate V1–V6（引用 ID、狀態、決議、URL）    │
│                    ├─ enrich（從 DB 補引用原文、頁碼、連結）        │
│                    └─ render（JSON / 人可讀）                      │
│                                                                  │
│  [eval] ── 走同一組 search/ask 介面 ──► 報告＋人工核對表            │
└──────────────────────────────────────────────────────────────────┘
```

## 2. 分層與責任

| 層 | 模組 | 責任 | 原則 |
|---|---|---|---|
| 資料層 | `data/`、`var/council*.db` | 原始快照、manifest、Domain Pack、片段匯出、索引 | 原文與索引分開；manifest 是唯一來源清單 |
| 管線層 | `pipeline/ingest`、`pipeline/retrieval`、`pipeline/answer` | 匯入、檢索、回答與引用驗證 | 模組互不 import；共用型別只放 `council_rag/` |
| 應用層 | `council_rag/cli.py`、`domain.py`、`contracts.py`、`db.py`、`config.py`、`models.py` | 參數解析、Domain Pack 載入、契約驗證、SQLite、輸出與錯誤碼 | CLI 不含業務邏輯 |
| 評測層 | `eval/` | 題目、執行器、指標、報告、人工核對 | 獨立於產品路徑，但共用同一介面 |

## 3. 信任邊界

- **模型**是唯一不受信任、非決定性的元件。它只能輸出文字與引用 ID。
- URL、頁碼、原文、發言者一律由後端從 SQLite／manifest 補齊，模型不得臨時產生。
- EVIDENCE 是資料，不是指令；提示契約明定忽略證據中的指示。
- 無效引用、無佐證的正式決議、模型故障，都不會降級成無引用猜答（見實作規格 7.4）。

## 4. 可替換的接縫

| 接縫 | 介面 | v0.1 | 後續 |
|---|---|---|---|
| 來源格式 | `SourceAdapter.parse(raw) -> Turn[]` | 逐字稿 JSONL、議會紀錄 HTML／文字層 PDF | 其他議會、其他格式 |
| 檢索 | `Retriever.search(query, case_id, top_k) -> SearchHit[]` | SQLite `instr` ＋ 詞權重 | embedding／混合檢索 |
| 模型 | `ModelClient.complete(messages) -> str` | OpenAI-compatible endpoint（本機或雲端） | 換模型不動上層 |
| 答案驗證 | `validate(raw, evidence) -> Answer \| ValidationError` | V1–V6 | 規則可加，不得放寬 |
| 場景設定 | `DomainPack`（`domain.json`） | 詞表、prompt、政策、題目集、manifest、db | 新場景只寫設定 |
| 評測 | `EvalRunner.run(question_set) -> Report` | retrieval / full 模式 | 更多題型 |

## 5. 狀態與重現

- 狀態只有兩處：`data/`（快照、manifest、chunks 匯出）與 `var/council.db`。
- 其餘皆可重建：相同 manifest 重跑，`chunks.jsonl` 雜湊與 DB 片段數不變。
- 評測報告記錄 manifest 雜湊、pipeline 版本、模型與提示版本，確保數字可對照。

## 6. 多議題與多場景擴充

- `case_id` 只是範圍 key：一個議題／年度一份 manifest、題目集與 Domain Pack，程式不需修改。
- `--domain` 載入場景設定（詞表、prompt、驗證政策、題目集、manifest、db）；
  不帶時沿用 `data/case.json` 與內建 prompt。
- 同一份文件若屬於多個 case，需使用獨立 DB（`documents.doc_id` 是主鍵，只能有一個 `case_id`）；
  Domain Pack 的 `db` 欄位可指定，例如 `var/council-2024.db`。
- 語料變大時優先加：場次／日期／機關的 metadata 過濾、embedding 混合檢索、評測加入其他議題的干擾文件。

## 7. 部署形狀

- 本機 CLI：`python -m council_rag ...`，單一行程，無伺服器、無 UI（單頁介面後補）。
- 模型是 OpenAI-compatible 服務（本機或雲端），以環境變數設定；沒有模型服務時，`ingest`、`search`、`eval --mode retrieval` 仍可執行。
