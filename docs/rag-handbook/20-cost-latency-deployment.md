# 第 20 章 成本、延遲與部署

> 對應大綱 20.1–20.5。一個在筆電上跑 10 題花了 20 分鐘、或在免費 API 上每三筆就撞 429 的原型，離能真正日常使用還有一段距離。
> 本章用本專案在弱 CPU、Apple M5 32GB 與雲端免費層上的真實數字，整理 RAG 的成本、延遲、快取、限流與部署取捨。

## 20.1 雲端 vs 本機：品質、速度、費用與可重現性

本專案實際跨三種硬體／服務環境跑過完整流程，差距一目了然：

| 環境 | 實測配置 | 速度／耗時表現 | 優點 | 限制 |
|---|---|---|---|---|
| **無 AVX2 舊 Linux CPU** | Ollama `bge-m3`／`gemma3:270m` | `bge-m3` 僅 3.9 tok/s（504 段需 ~6 小時）；270m 單題 3 分 19 秒仍 `invalid_schema` | 零額外花費 | 不適合跑 7B+ LLM 與全量 embedding，只適合跑 retrieval 與測試 |
| **本機 Apple M5 / 32GB（Metal）** | llama.cpp `qwen2.5-7b/14b/32b Q4_K_M`、`bge-m3 Q8_0` | 32B 約 5.6–12 tok/s（視 context 8k/16k）；504 段 embedding 數十秒完成 | 零 API 費、完全離線、權重凍結可重現 | 記憶體上限 ~32B Q4；多輪 critic＋map-reduce 單題耗時仍以分鐘計 |
| **雲端 API（Voyage / OpenRouter）** | `voyage-4` / `rerank-2.5` / `nemotron-3.5-lightning:free` | 單次請求秒級完成，免吃本機記憶體 | 可彈性切換頂級模型與專用 reranker | 免費層限速極嚴、付費按 token 計費、供應商可能靜默更新模型權重 |

**實務選型經驗**：
- **切段、SQLite 檢索、驗證器與評測指標永遠留本機**（毫秒級、零費用、100% 決定性）。
- **本機 32B＋單輪 critic（`prompt-v4`）**與 **`v6`（map-reduce 多 8 次呼叫）**同為 4/7，但延遲差了數倍——計算投資報酬率時，**每次額外的 LLM 呼叫都要算進延遲與費用帳本**。

## 20.2 快取策略：Embedding 快取與答案快取

RAG 管線裡最不該重複付錢／花時間的兩件事是 **embedding** 與 **重複評測呼叫**。

### 1. Embedding 快取（已實作）
`scripts/compare_retrievers.py` 的快取設計有三個關鍵細節：
- Key 為 `sha256(model_key + "\x00" + text)`，其中 `model_key` 包含模型名稱、維度與 `input_type`。
- **增量寫回**：每完成一個 batch（例如 8 或 32 筆）就立刻寫回 `var/embeddings-<slug>.json`；中途若遇到 429、斷線或逾時，重跑會直接從斷點續跑，前面已經算完的向量一筆都不浪費。
- **自然失效**：換模型、換維度或加 `--input-type` 都會產生不同 `model_key` 與檔名，絕不混用舊向量。

### 2. 答案與重排快取（設計原則）
若要加上答案快取，快取 key **絕不能只有問題文字**，必須包含整個決定性上游指紋：
`sha256(manifest_sha256 + chunker_version + query + top_k + prompt_version + model_name)`。
只要資料、切段、提示或模型任一項變動，快取即失效；而且只有在 `temperature=0` 時答案快取才具一致性意義。

## 20.3 Rate Limit 與退避重試

接雲端服務（特別是免費層或初期配額）幾乎一定會撞上 **HTTP 429（Too Many Requests）**。

本專案在接 Voyage AI 免費層（限額 **3 RPM／10K TPM**）時，如果直接拿預設 batch=32 連打，幾秒內就會被擋。`scripts/compare_retrievers.py` 用兩層機制把 504 個片段穩穩跑完：

1. **主動節流（client-side pacing）**：透過 `--batch 8 --pause 21` 控制每批大小與批次間隔，把請求頻率壓在 3 RPM 以下，盡量不觸發限流。
2. **被動退避重試（exponential / linear backoff + `Retry-After`）**：
   ```python
   if exc.code == 429 and attempt < 5:
       retry_after = (exc.headers or {}).get("Retry-After")
       wait = float(retry_after) if retry_after else min(60, 15 * (attempt + 1))
       time.sleep(wait)
       continue
   ```
   先尊重伺服器回傳的 `Retry-After` 標頭，沒有時才遞增等待（15s → 30s → 45s → 60s），並搭配上節的**每批落盤快取**，就算整段跑完失敗也能斷點續傳。

## 20.4 批次 API 與離峰作業

RAG 系統的運算可以清楚切為兩條時間線：
- **離線（Offline / Ingest 時）**：解析文件、切段、建全文與向量索引、離線事件摘要或時間線抽取。這類工作**不追求即時延遲**，非常適合丟給供應商的 **Batch API**（常見享 50% 折扣且配額較寬）或排在本機夜間離峰執行。
- **線上（Online / Query 時）**：檢索、重排、生成回答與驗證。這類工作直接影響使用者體感，應盡量把繁重步驟前移到離線，線上只保留必要呼叫。

例如本專案的 2024 年度語料有 5,143 個片段，離線建一次 SQLite 索引不到 2 秒，離線算一次全量 embedding 只要做一次並長期快取；反而是在線上開 `--map-reduce` 每題多打 8 次 LLM，對即時互動的傷害最大。

## 20.5 打包：CLI、API 服務與容器

依專案成熟度與使用情境，RAG 的部署通常分三階演進，不需要一開始就跳到最重的一階：

1. **單機 CLI（本專案現行形態）**：
   - `python -m council_rag ingest|search|ask|eval`，執行期**零第三方依賴**（只用 Python 標準庫），靠 `scripts/clean_room.sh` 驗證全新目錄可從零重建。
   - 最適合研究驗證、個人查證工具、批次評測與可重現專案交付。
2. **輕量本地 API／單頁 Web UI**：
   - 在現有 `pipeline/` 上包一層薄 HTTP 介面（如 FastAPI／標準庫 `http.server`），把 `ask()` 與 `search()` 暴露給本機單頁瀏覽器介面，方便使用者點選引用直接展開原文與時間軸。
3. **容器化服務（Docker）**：
   - 當需要團隊共用、排程自動更新議會新場次、或同時維護多個 Domain Pack 與背景排程時，將 CLI／API 與 SQLite 掛載卷打包進容器，外部模型 endpoint 與金鑰透過環境變數注入，維持映像檔無狀態、不含資料也不含密鑰。

## 20.6 作法改進

1. **為 `OpenAIClient` 補上 429 退避重試與耗時統計**：目前 `scripts/compare_retrievers.py` 有 429 重試，但 `pipeline/answer/client.py` 遇到 HTTP 429 會直接報錯；加上有限次退避並紀錄每次呼叫耗時與 token 用量，方便比較各模型真實成本。
2. **向量快取改存 SQLite 或二進位格式**：目前 `var/embeddings-*.json` 每批全檔重寫 JSON，在 504 片段尚可，但若擴展到 2024 年度 5,143 片段（1024 維 float JSON 會膨脹到數十 MB），每批重寫會變慢，應改為 SQLite 單筆 `INSERT OR REPLACE`（BLOB）。
3. **精簡預設執行路徑**：把 `ask` 的預設策略維持在單輪 critic（`prompt-v4` 等級延遲），避免預設跑 2 輪 critic 或 map-reduce 造成互動等待過長。

## 本章重點

- 成本與延遲不能只看單次推論速度，還要看整條流程呼叫幾次模型（單輪 critic 2 次 vs map-reduce 11 次）。
- Embedding 快取必須把模型設定編進 key、每批增量寫盤，才能在限速或斷線時安全續跑。
- 面對雲端限流（如 Voyage 免費層 3 RPM），應同時做主動節流（batch＋pause）與被動退避重試（尊重 `Retry-After`）。
- 能移到離線 ingest 做的工作，就不要留在線上查詢期拖慢使用者體驗；部署從零依賴 CLI 起步，有共享需求再包 API 與容器。

## 練習

1. 估算在 Voyage 免費層（3 RPM、10K TPM）下，為 2024 年度語料（5,143 片段、假設平均每段 400 tokens）建完一次全量 embedding 至少需要多少分鐘？該怎麼設定 `--batch` 與 `--pause` 才不會觸發 TPM 上限？
2. 讀 `pipeline/answer/client.py` 與 `scripts/compare_retrievers.py` 的 `_post_json()`，比較兩者對 HTTP 429 與 HTTP 400 的處理差異。
3. 如果要把 `council_rag` 包成一個本機唯讀 Web UI 讓非技術人員查詢松林國小案件，畫出最少需要哪兩個 HTTP 端點，並說明如何確保它依然保有「來源 URL 由後端補齊」的信任邊界。

<details>
<summary>參考解答</summary>

1. **Voyage 免費層（3 RPM、10K TPM）算完 2024 年度 5,143 片段的耗時估算**：
   - 總 token 量約 $5,143 \times 400 \approx 2,057,200$ tokens。
   - **受限於 TPM（每分鐘最多 10,000 tokens）**：至少需要 $2,057,200 / 10,000 \approx \mathbf{206\text{ 分鐘}}$（約 **3.4 小時**）。
   - **參數設定**：每分鐘最多 3 次請求且總 token ≤ 10,000 → 每次請求應控制在約 3,000 tokens 內（$3,000 / 400 \approx 7\text{–}8$ 筆），因此設 `--batch 7`（或 `8`）搭配 `--pause 21`（每 21 秒發 1 批，每分鐘約 2.85 批，約 8,000–9,100 TPM），即可在不撞 429 下靠快取增量跑完（實務上建議改用付費層或本機 Apple M5 Metal 幾分鐘跑完）。
2. **`client.py` vs `compare_retrievers.py` 對 HTTP 429 與 400 的處理差異**：
   - **HTTP 400**：`pipeline/answer/client.py` 偵測到 `400` 且 payload 含 `response_format` 時，自動移除 `response_format` 重試一次；`compare_retrievers.py` 的 `_post_json()` 遇到 `400` 直接終止報錯（因此它預先在程式裡避開送 Voyage 不接受的 `encoding_format="float"`）。
   - **HTTP 429**：`compare_retrievers.py` 會讀取 `Retry-After`（沒有就線性退避 15s→30s→45s→60s）最多重試 5 次；`client.py` 目前沒有 429 退避重試，遇到 429 會直接拋 `ModelError("model_http_error", ...)`。
3. **本機唯讀 Web UI 的最小兩端點與信任邊界**：
   - **最小兩端點**：
     - `GET /api/search?case=hsq-songlin&q=...&top_k=8` → 回傳 `SearchOutput` JSON（供即時預覽候選片段）。
     - `POST /api/ask`（body：`{"case_id": "hsq-songlin", "question": "..."}`）→ 呼叫 `pipeline.answer.service.ask()` 回傳 `AnswerOutput` JSON。
   - **守住信任邊界**：後端只回傳通過 V1–V6 驗證的結構化 `claims` 與由 SQLite 查表組裝的 `citations`（含 `source_url`、`excerpt`、`page`）；前端**絕不把 `claim.text` 當成 HTML 或連結解析**（一律純文字 escape），所有可點擊超連結只取自 `citations[cid].source_url`。

</details>
