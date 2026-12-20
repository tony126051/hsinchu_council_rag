# 第 21 章 可觀測性與維運

> 對應大綱 21.1–21.4。RAG 上線或進入長期迭代後，最可怕的不是報錯崩潰，而是「系統靜默變差」：
> 上游資料換了格式、供應商悄悄更新模型、某個同義詞改動把另一題擠出 Top-8。本章整理讓 RAG 長期維持可控的四個支柱：追蹤、版本管理、回歸測試與線上 A/B。

## 21.1 日誌與追蹤：看清每一次檢索與呼叫

傳統 Web 服務只要記 HTTP 狀態碼與耗時；但 RAG 每次回答可能失敗在五個不同環節，如果沒有端到端追蹤（trace），使用者回報「這題答錯了」時你根本無從下手。

一次完整的 RAG 查詢 trace 至少應記錄六塊資訊：

```
trace_id / timestamp
  ├── 1. 輸入：case_id, domain_id, 原始 query, scope_query 改寫後文字
  ├── 2. 檢索：query_terms(含權重), candidates 數, matched_meetings 數, Top-k (chunk_id, score)
  ├── 3. 生成：model, endpoint, prompt_version, 呼叫次數(主輪/重試/critic), 耗時, token 用量
  ├── 4. 驗證：V1–V6 結果, 是否觸發重試, V3 移除數與 warnings
  ├── 5. 輸出：status, claims 數, citation_ids, missing
  └── 6. 資料快照：manifest_sha256, chunker_version, normalization_version
```

**本專案目前的做法與邊界**：
- 在 `eval --mode full` 路徑上，`eval/reports/<timestamp>-full.json` 已經完整保留了檢索清單（`retrieved_ids`、`candidates`、`matched_meetings`）、驗證結果（`auto`）、模型輸出（`answer`）與設定快照（`config`）。
- 在 CLI 互動路徑上，嚴格遵守「**stdout 只輸出結果（`--json` 為單一合法 JSON），診斷與錯誤一律走 stderr**」，方便外部管線收集日誌而不汙染輸出。

## 21.2 版本管理：資料、切段、Prompt 與模型四軸對齊

RAG 的行為由四個會獨立演進的軸共同決定；少鎖住任何一軸，實驗就不可重現：

| 軸線 | 本專案的版本欄位 | 變更時的連鎖影響 |
|---|---|---|
| **資料（Corpus）** | `manifest_sha256`、每份文件的 `sha256`、`source_revision` | 新增或修改原始檔 → 觸發增量 `ingest` |
| **切段與正規化** | `chunker_version`（`chunk-v1` → `v3`）、`normalization_version`（`norm-v1`） | 改變 `search_text` 須重建 DB；改變切段邊界（`chunk_id`）須重標 `gold_evidence_sets`（決策 D5） |
| **提示與政策** | `PROMPT_VERSION`（`prompt-v1` → `v6`）、`PromptPack.version`、`AnswerPolicy` | 影響生成與驗證行為，新舊分數不可混為一談 |
| **模型與服務** | `model.name`、`model.endpoint`（與本機 GGUF 檔名／量化版本） | 雲端模型標籤（如 `:free` 或無日期別名）可能被供應商靜默升級，需額外記錄執行日期 |

本專案把前兩軸存進 SQLite 的 `meta` 表，後兩軸連同 `questions_sha256` 寫進評測報告 `config` 區塊，並在實作規格第 14 節定下紀律：**任何契約或評分規則變更都必須升版並留紀錄，不可默默修改**。

## 21.3 回歸測試與 Golden Set

長期維運 RAG 系統時，「修 A 壞 B」幾乎是常態——例如調整 `terms-v1` 停用字表或加了新同義詞，可能把 Q06 救起來，卻意外把 Q04 擠出 Top-8。

建立三層防退化護網：

1. **快速單元與契約測試（每次 commit 必跑，秒級完成）**：
   - 本專案目前有 **81 個 `pytest` 測試**，完全不依賴外部 LLM（使用假模型與 `tests/fixtures/`），涵蓋正規化、切段冪等、詞彙權重、跨場上限、V1–V6 驗證分支、Domain Pack 載入、CLI 結束碼與 `eval` 報告格式。
2. **無模型檢索回歸（每次改資料／切段／檢索必跑）**：
   - 在凍結的 Golden Set 上跑 `--mode retrieval` 與 `scripts/audit_questions.py`：
     - 單案基準 `eval/questions.jsonl`（必守 **7/7**）
     - 單案擴充 `eval/questions-v2.jsonl`（必守 **16/16**）
     - 2024 年度 `eval/questions-2024.jsonl`（追蹤 **75/89** 不倒退）
   - 搭配 `scripts/clean_room.sh` 在乾淨暫存目錄重建索引並重跑評測，抓出隱藏的本機狀態依賴。
3. **定期端到端 Full 評測（改 prompt、換模型或發版前跑）**：
   - 跑 `--mode full` 檢查自動指標（拒答、無效引用 0、禁止主張 0），並針對變動題做人工複核，核對結果存入 `eval/reviews/`。

## 21.4 A/B 與線上評測

當系統開始面對真實使用者（而不只是固定的 10 題或 93 題），離線 Golden Set 會慢慢落後於真實提問分布（例如民眾開始用不同說法問新議題）。

維運上需要建立兩條回饋管道：
- **離線 A/B（發版前）**：固定同一份 `questions_sha256` 與 `manifest_sha256`，一次只切換一個變因（如 `prompt-v4` vs `v5`、或關鍵字 baseline vs 加權 RRF），同時比較品質指標、拒答率、違規數與延遲。
- **線上觀察與回饋回流（上線後）**：
  - 追蹤高訊號異常：檢索 0 命中率、`status="insufficient"` 比例驟升、V1–V6 重試率與結束碼 4/5 比例、使用者點擊引用展開原文的比例。
  - **把真實失敗提問收編進新版 Golden Set**：定期抽樣使用者提問與回饋，經去識別化與人工標註後加入下一版題本（如從 v1 的 10 題擴充到 v2 的 21 題與年度 93 題），但**永遠保留舊版凍結題本做縱向歷史對照**。

## 21.5 作法改進

1. **補上結構化 `ask` 呼叫日誌（可選 `--trace-log`）**：將單次 `ask` 的檢索分數、各輪耗時、token 用量與重試紀錄以 JSONL 附加寫入 `var/traces.jsonl`，讓互動查詢也具備跟 `eval` 一樣的可觀測性。
2. **CI 自動化回歸**：在 GitHub Actions 跑 `pytest -q`、`scripts/clean_room.sh` 與 `scripts/audit_questions.py`，確保每次 push 都驗證零依賴重建與題本一致性。
3. **模型回應中繼資料記錄**：在 `OpenAIClient` 一併回傳 `usage`（prompt_tokens／completion_tokens）與實際延遲秒數，寫進 `eval/reports/*.json`，讓品質與成本能畫在同一張表上比較。
4. **DB 與程式版本一致性防呆**：`search`／`ask` 啟動時檢查 SQLite `meta.chunker_version` 是否與現行程式版本相符，若不相符立即在 stderr 告警提醒重跑 `ingest`，杜絕「改了程式卻忘了重建 DB」的烏龍。

## 本章重點

- RAG 維運必須追蹤整條管線（查詢改寫 → 檢索分數 → 生成輪次 → 驗證結果 → 版本快照），不能只記有沒有報錯。
- 資料、切段、提示、模型四條軸線都要版本化並寫進報告，實驗結果才具備可比性與可重現性。
- 三層防退化護網（免模型單元測試 → Golden Set 檢索回歸＋clean-room → 定期 full 人工抽核）能用最低成本守住品質底線。
- 線上回饋要定期沉澱成新版 Golden Set，但不可破壞既有凍結基準，才能長期看見系統到底是在進步還是原地打轉。

## 練習

1. 執行 `scripts/clean_room.sh` 並閱讀其腳本內容，列出它驗證了哪些「可重現性假設」，以及哪一類 bug 是只跑 `pytest` 抓不到、但 clean-room 抓得到的。
2. 設計一個在 `council_rag/cli.py` 啟動時檢查 `meta.chunker_version` 是否過期的機制，說明遇到版本不符時應該「印出警告繼續跑」還是「直接以結束碼 3 中止」，各自適合什麼情境。
3. 打開 `eval/reports/` 裡最早與最新的兩份 full 報告 JSON，對照兩份 `config` 區塊，確認是否能光靠這兩份 JSON 就完整還原當時的實驗條件；列出還缺哪一兩個欄位（例如 context 長度、`refine` 開關）。

<details>
<summary>參考解答</summary>

1. **`scripts/clean_room.sh` 驗證的可重現性假設與 `pytest` 抓不到的 bug**：
   - **驗證的假設**：① 僅靠 repo 追蹤檔案＋原始切片（不含 `var/` 與既有 `chunks.jsonl`）即可重建完整索引；② 全新 `.venv` 只裝 `pytest` 就能跑完程式（驗證零執行期第三方依賴）；③ `ingest → eval --mode retrieval` 在不同工作目錄下路徑解析不報錯。
   - **`pytest` 抓不到、clean-room 抓得到的 bug**：不小心引入了開發機全域已裝但沒寫進 `pyproject.toml` 的套件；程式碼寫死絕對路徑或依賴本機舊的 `var/council.db`；忘記把新模組放進複製／打包清單。
2. **啟動時檢查 `meta.chunker_version` 過期：警告 vs 中止的取捨**：
   - 在 `cli.py` 連線 DB 後比對 `db.get_meta(conn, "chunker_version")` 與 `pipeline.ingest.chunker.CHUNKER_VERSION`。
   - **適合印出 stderr 警告繼續跑**：日常探索性的 `search`／`ask`，使用者可能只想先查一下舊 DB，不該因剛 pull 程式碼就完全不能查。
   - **適合以結束碼 3 中止（或加 `--strict`）**：正式 `eval` 或 CI 評測流程，避免拿「舊 DB（如 `chunk-v2`）＋新題本（依賴 `chunk-v3` 標題索引）」跑出假性低分而誤判實驗結論。
3. **最早與最新 full 報告的 `config` 對照與缺漏欄位**：
   - 現有 `config` 已記錄 `manifest_sha256`、`chunker_version`、`normalization_version`、`prompt_version`、`model`（`name`、`endpoint`）、`questions_sha256`（外層有 `top_k`），已能還原大多數條件。
   - **尚無法單靠 JSON 還原的關鍵條件**：`refine` 輪數／開關（`--no-refine`）、`map_reduce` 開關（`--map-reduce`）、伺服器端的 `context_size`（例如 8k vs 16k）、`domain_id`、以及對應的 `git_commit` SHA。

</details>
