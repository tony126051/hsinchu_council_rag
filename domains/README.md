# Domain Packs

一個 **Domain Pack** 是一個目錄，裝著「單一 RAG 場景」的全部設定。
程式碼保持通用，新場景只要寫設定，不必改 Python。

```
domains/
  <domain-id>/
    domain.json        # 必要：場景設定
    prompts/           # 選配：覆寫預設 prompt
      system.md
      map.md
      refine.md
      refine_subq.md
    questions.jsonl    # 選配：評測題目集（也可放在別處，用 eval.questions 指向）
```

## 最小範例

```json
{
  "domain_id": "my-domain",
  "name": "我的 RAG 場景",
  "case_id": "my-case",
  "case_name": "單一議題的範圍",
  "entities": {
    "anchors": ["主要機構或地點"],
    "locations": ["地址", "路段"],
    "case_numbers": ["案件編號"],
    "synonyms": { "正式名稱": ["口語說法"] }
  },
  "source": { "manifest": "../../data/manifest.json" },
  "prompts": {
    "version": "prompt-v1",
    "system": "prompts/system.md",
    "map": "prompts/map.md",
    "refine": "prompts/refine.md",
    "refine_subq": "prompts/refine_subq.md"
  },
  "answer": {
    "claim_types": ["proposal", "agency_response", "formal_decision"],
    "formal_claim_type": "formal_decision",
    "formal_doc_types": ["minutes", "bill"]
  },
  "eval": { "questions": "questions.jsonl" }
}
```

## domain.json 欄位

| 欄位 | 必要 | 說明 |
|---|---|---|
| `domain_id` | 是 | 唯一識別碼 |
| `name` | 否 | 顯示名稱 |
| `case_id` / `case_name` | 否 | 覆寫 `case_file` 或資料庫中的案件識別 |
| `case_file` | 否 | 既有案例詞表（JSON）；`entities` 會合併在上面 |
| `entities` | 否 | 檢索詞表：`anchors`（查詢聚焦錨點）、`locations`、`case_numbers`、`synonyms`、`protected_terms`（任何不想被斷詞拆開的詞）。`schools` 是 `anchors` 的舊別名 |
| `source.manifest` | 否 | `ingest` 的預設 manifest（`--manifest` 可覆寫） |
| `prompts` | 否 | 覆寫預設 prompt。值是 `.md`／`.txt` 路徑（相對於 domain 目錄）或直接給文字；`version` 會寫進評測報告 |
| `answer.claim_types` | 否 | 允許的主張類型（預設 `proposal`、`agency_response`、`formal_decision`） |
| `answer.formal_claim_type` | 否 | 需要正式議事文件佐證的主張類型 |
| `answer.formal_doc_types` | 否 | 哪些 `doc_type` 算正式議事文件 |
| `answer.min_cjk_ratio` | 否 | 0–1；主張的中文比例低於此值就要求模型修正（預設 0，不檢查） |
| `eval.questions` | 否 | `eval` 的預設題目集（`--set` 可覆寫） |

## 建立新場景的流程

1. **資料**：用現有 manifest／SQLite schema 匯入（`ingest`）。新的來源格式要在
   `pipeline/ingest/adapters.py` 加轉接器，這是刻意的程式碼接縫，不是設定能解決的事。
2. **詞表**：把場景裡的錨點、地點、案號、同義詞寫進 `entities`。
3. **Prompt**：複製 `pipeline/answer/prompt.py` 的預設文字到 `prompts/*.md` 再改；
   主張類型、JSON 契約要和 `answer` 政策一致。
4. **題目集**：照 `eval/questions.jsonl` 的格式（每行一題，gold evidence 用 chunk ID）。
5. **執行**：

```bash
python -m council_rag --domain my-domain ingest
python -m council_rag --domain my-domain search --case my-case "查詢"
python -m council_rag --domain my-domain ask --case my-case "問題"
python -m council_rag --domain my-domain eval --mode retrieval
```

不帶 `--domain` 時，行為與舊版相同：自動沿用 `data/case.json` 與程式內建 prompt。

## 現有範例

- `hsinchu-council/`：新竹縣議會通學安全追蹤，沿用 `data/case.json`、
  `data/manifest.json`、`eval/questions.jsonl`，prompt 用程式預設值。
- `hsinchu-council-2024/`：2024 年度語料（35 場逐字稿、17 份會議摘要、1,831 筆議案），
  使用獨立 DB `var/council-2024.db`、`data/manifest-2024.json`、`eval/questions-2024.jsonl`。
