# 第 19 章 隱私、授權與合規

> 對應大綱 19.1–19.4。技術上能抓得到、送得出去的資料，法律與授權上未必能重散布或外送。
> 在 RAG 系統裡，授權與隱私不是上線前補一頁免責聲明就能解決的事，它會直接決定你的架構：原檔進不進版控、能不能用雲端 API、引用怎麼顯示。

## 19.1 公開資料與非公開資料的界線

開始收集語料前，第一件事是把每份來源分級，因為「找得到」不等於「能公開重散布」：

| 級別 | 範例 | 儲存與版控 | 檢索與引用 |
|---|---|---|---|
| **明確開源授權的公開資料** | 歐噴資料庫 `openfun/tw-cc-data`（CC BY 4.0） | 可保留本機快照，須留存署名與出處 | 可引用原文、附公開來源連結 |
| **公開但重用條件未明** | 新竹縣議會網站會議紀錄原檔 | 只在 repo 保留來源連結與取得指引，**不將原檔重散布**（決策 D3） | 本機可建立索引與核對，引用指回官方 URL |
| **內部／非公開資料** | 企業內部 Wiki、客服工單、病歷、未公開公文 | 嚴格權限控管（ACL），不可進公開 repo | 必須做文件層級權限過濾（security trimming），避免跨權限洩漏 |

若系統同時索引多個權限等級的文件，**權限檢查必須發生在檢索階段（SQL `WHERE`），而不是生成之後**——否則未授權文件已經進了 LLM 上下文，就算最後擋下引用，資訊仍可能從摘要文字滲漏出來。

## 19.2 個資與人名處理

議會逐字稿的特殊處在於**人名同時具有兩種完全不同的性質**：

- **公職人員與民意代表的職務發言**（如議員吳傳地、何智達，工務處長戴志君）：屬於公開問政紀錄，人名本身就是核心檢索鍵（本專案 `chunk-v2` 特意將 `speaker` 併入索引與受保護詞表）。
- **一般民眾與陳情人的個資**：實務上部分陳情案、質詢附件或會議紀錄可能夾帶一般民眾姓名、電話、住址、車牌或地號。

**實務處理準則**：
1. **最小化收集**：母規格第 2 節明定「公開測試資料只採與案件相關的會議材料，不另外收集個資」。
2. **去識別化（PII redaction）只在授權與需求明確時執行**：對內部客服、醫療、人資語料，應在 ingest 前置階段遮罩身分證號、電話、Email（替換為 `[PHONE]`、`[EMAIL]`），同時把遮罩規則版本化；對公開議事紀錄，則不應誤刪公職人員姓名而破壞查證功能。
3. **不把查詢日誌變成新個資庫**：線上服務記錄使用者提問時，須注意提問本身可能含使用者個資，應設定留存期限與遮罩策略。

## 19.3 雲端外送的判準

在把語料或查詢送到外部 API（OpenRouter、Voyage、OpenAI、Gemini）之前，應過一張四題檢查清單：

1. **資料性質**：是否屬於可公開存取的資料？（本專案在決策 D8 確認：新竹縣議會公開逐字稿與議案無外流風險，因此 v0.2 可安全使用 Voyage 雲端 embedding／rerank 與 OpenRouter 雲端模型比較。）
2. **供應商資料使用條款**：API 輸入是否會被拿去訓練模型？保留天數（zero-data-retention vs 30 天稽核）是否符合組織規範？特別注意**免費層（free tier）**端點常附帶較寬鬆的資料記錄條款，絕不可拿免費端點送機密或含個資的內部文件。
3. **架構可切換性**：把模型與 embedding 抽成 OpenAI-compatible 介面（環境變數 `COUNCIL_RAG_BASE_URL`），讓同一套程式碼在「公開資料」走雲端、在「敏感場景」無痛切回本機 llama.cpp／Ollama。
4. **金鑰管理**：所有 API key 只放環境變數（`COUNCIL_RAG_API_KEY`、`VOYAGE_API_KEY`、`OPENROUTER_API_KEY`），永不寫進 `domain.json`、報告或 git 版控。

## 19.4 授權標示與再利用

許多專案在匯入語料後就把授權丟在腦後，這是開源與公共資料應用最常見的合規破口。

本專案把授權直接編進**資料契約**（`data/manifest.json` 與 SQLite `documents` 表）：
- 每份文件強制有 `attribution`、`source_url`、`retrieved_at`、`source_revision` 四個欄位，缺值留空、不猜測。
- 歐噴資料庫子集明確標註：`資料來源：歐噴資料庫（openfun/tw-cc-data），CC BY 4.0。` 並在 `README.md` 保留署名。
- 議事錄 PDF 在授權未明時（決策 D3），repo 僅保留 `manifest.json` 記錄與 `scripts/export_case_snapshot.py` 重建腳本，`data/raw/` 預設不隨便重散布未確認授權的原檔。

這樣即使語料後來再切段、轉存 SQLite、產出評測報告或接上前端頁面，每一則引用都能一路追回它的原始出處與授權文字。

## 19.5 作法改進

1. **在 `render.py` 輸出自動附上 `attribution` 摘要**：目前署名存在 `manifest.json`、`documents` 表與 `README.md`，在 `ask` 人可讀輸出的結尾自動彙整本次引用文件的署名文字，讓分享單次問答截圖時也符合 CC BY 4.0。
2. **為 Domain Pack 增加 `privacy_level`／`allow_cloud` 宣告**：若未來把同一套程式碼套到內部非公開文件，可在 `domain.json` 明定 `allow_cloud: false`，由程式在呼叫非 `localhost` 端點前直接擋下，防止人為設錯環境變數外洩資料。
3. **建立 PII 掃描前處理勾點**：在 `pipeline/ingest/` 預留可選的正規表達式檢查（手機號、身分證字號、Email），匯入非公開或陳情語料時可自動告警或遮罩。

## 本章重點

- 公開可瀏覽不等於可重散布；授權未明的原檔只保留來源連結與取得方式（決策 D3），不直接重散布。
- 權限與隱私控制必須落在資料與檢索層，不可留到生成後才補救。
- 雲端外送前必須確認資料分級、供應商條款（特別留意免費層），並用統一介面維持「公開可上雲、敏感留本機」的切換彈性。
- 把 `attribution` 與 `source_url` 寫進 `manifest.json` 與資料庫 schema，合規才能隨每一筆引用自動傳遞。

## 練習

1. 檢查 `data/manifest.json` 與 `README.md`，確認目前 5 份文件各自的 `source_url` 與 `attribution` 是否完整，並說明若把系統改為對外公開網站，還需要補上哪些授權標示。
2. 設計一個 `domain.json` 的安全欄位 `allow_cloud: bool`，並寫出 `pipeline/answer/client.py` 檢查 `base_url` 是否為本機位址（`127.0.0.1` / `localhost` / `::1`）的阻擋邏輯。
3. 假設要把本專案套用到「醫院內部臨床指引與病歷問答」，列出哪些資料可以直接套用現有流程、哪些步驟必須新增去識別化與權限控管。

<details>
<summary>參考解答</summary>

1. **`data/manifest.json` 署名檢查與對外網站補件**：
   - 目前 5 份文件都完整填有 `source_url`（新竹縣政府議案頁或新竹縣議會議事錄 PDF 連結）與 `attribution`（`資料來源：歐噴資料庫（openfun/tw-cc-data），CC BY 4.0。原始來源：新竹縣議會及新竹縣政府公開資料。`）。
   - **改為對外公開網站時須補上**：① 明確附上 **CC BY 4.0 授權條款連結**與**資料集網址**（符合 CC BY 4.0 完整標示要求）；② 註明是否對原文做了任何修改（本專案未改原文，僅於索引正規化）；③ 在每頁／每則問答結果下方固定顯示來源連結與免責說明（AI 整理僅供輔助，以官方正式議事錄為準），且絕不提供未確認授權之官方 PDF 原檔託管下載。
2. **`allow_cloud` 欄位與本機端點檢查邏輯**：
   ```python
   from urllib.parse import urlparse

   LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

   def assert_endpoint_allowed(base_url: str, allow_cloud: bool) -> None:
       if allow_cloud:
           return
       host = (urlparse(base_url).hostname or "").lower()
       if host not in LOCAL_HOSTS:
           raise ConfigError(
               f"此 Domain Pack 禁止外送雲端（allow_cloud=false），但端點為：{base_url}"
           )
   ```
   - 在 `OpenAIClient.__init__()` 或 CLI 建立 client 前呼叫，從源頭擋下誤設外部 API 的風險。
3. **套用到「醫院內部臨床指引與病歷問答」的分流**：
   - **可直接沿用**：公開或院內通用的**臨床指引（guidelines）**可直接走現有 `ingest → search → ask → V1–V6`（把 `formal_doc_types` 設為 `["guideline"]`），但仍建議預設 `allow_cloud=false` 跑院內主機。
   - **必須新增去識別化與權限控管**：**病歷資料**屬特種敏感個資，必須：① 強制全院內離線部署（嚴禁送外部 API）；② 在 ingest 前做嚴格 PII 去識別化（姓名、病歷號、身分證字號、生日、電話）；③ 導入醫師／科別層級 ACL，在 SQL 查詢階段過濾權限並保留稽核存取日誌（audit log）。

</details>
