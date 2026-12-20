# 第 25 章 雲端 vs 本機部署

> 對應大綱 25.1–25.4。雲端與本機不是非黑即白的二選一；實務上最常見、也最划算的架構是**混合部署**——把無狀態、算力重的推論彈性放上雲端（或本機 GPU），把資料、索引與評測牢牢留在自己手上。

## 25.1 什麼適合放雲端：Chat、Embedding 與 Rerank

RAG 管線裡有三類運算高度吃 GPU 矩陣計算，且本身**無狀態（stateless）**，只要透過標準 HTTP API 即可隨時替換：

| 元件 | 雲端優勢 | 本機優勢 | 本專案實測 |
|---|---|---|---|
| **Chat 生成模型** | 可用最強推理模型、免 32GB+ 記憶體、回應快 | 離線零費用、權重凍結可重現、機密資料不外流 | Apple M5 本機跑 Qwen2.5 7B/14B/32B；OpenRouter 跑 `nemotron-3.5-lightning:free` |
| **Embedding** | 幾秒到幾分鐘算完、不挑本機硬體 | 零 API 費、無 RPM/TPM 限流 | 弱 CPU 跑 `bge-m3` 需 6 小時 → 換 M5 Metal 或 Voyage 雲端幾十秒完成 |
| **Rerank** | 只送 Top-20～50，每次查詢成本極低 | 可本機跑 `bge-reranker-v2-m3` 完全離線 | Voyage `rerank-2.5`（候選 20 筆重排）實測 7/7 |

前提只有一個（對應第 19 章決策 D8）：**送出前先確認資料隱私與授權允許上雲**。新竹縣議會公開資料沒有外流風險，所以三者皆可自由在雲端與本機間切換。

## 25.2 什麼通常留在本機：資料庫、切段與評測

與推論相反，以下四件事**強烈建議留在自己可控的本機（或自有伺服器）**：

1. **原始快照與 Manifest（`data/`）**：掌握檔案雜湊與授權來源，不依賴外部託管平台隨時下架或改版。
2. **解析與切段（`pipeline/ingest/`）**：確保 `chunk_id` 與 `original_text` 100% 可重現、不受外部 SaaS 解析規則暗中變動影響。
3. **資料庫與索引（`var/council*.db`）**：SQLite 單檔就在本機磁碟，毫秒級檢索、隨時可備份、換供應商完全不用重新搬遷資料（零 vendor lock-in）。
4. **驗證器與評測指標（`pipeline/answer/validate.py`、`eval/`）**：裁判必須在自己家裡，才能用完全相同的尺去公平比較本機 7B、本機 32B 與各家雲端模型。

## 25.3 金鑰管理：環境變數，永不進版控

一旦系統開始接雲端服務，金鑰外洩就是最常見的工程事故。本專案守住四條基本紀律：

1. **全部透過環境變數注入**（`council_rag/config.py`）：
   ```bash
   export COUNCIL_RAG_BASE_URL=https://openrouter.ai/api/v1
   export COUNCIL_RAG_MODEL=...
   export COUNCIL_RAG_API_KEY=...          # 本機服務可留空
   export COUNCIL_RAG_TIMEOUT=600
   ```
   比較腳本另支援 `VOYAGE_API_KEY`、`OPENROUTER_API_KEY`，依 `base_url` 主機名自動挑選對應金鑰（`scripts/compare_retrievers.py`）。
2. **金鑰絕不進檔案與報告**：`domain.json`、`manifest.json`、`.py`、`eval/reports/*.json` 全部只記錄 `endpoint` 與 `model`，絕不寫入或印出 `api_key`。
3. **本機豁免規則**：當 `base_url` 主機為 `127.0.0.1`、`localhost` 或 `::1` 時，允許 `api_key` 為空；連向外部主機卻沒設金鑰時，立刻提早報錯（結束碼 4），不浪費時間送無效請求。
4. **敏感檔案進 `.gitignore`**：本機若有 `.env` 或測試暫存檔，一律列入 `.gitignore` 防止誤 commit。

## 25.4 供應商混搭：Chat 一家、Embedding 一家、Rerank 一家

很多人誤以為「選了 OpenAI 就得全套用 OpenAI」或「選了本機就全部不能接雲端」。其實只要每個接縫講標準 HTTP/JSON 協議，**各元件完全可以各自挑性價比最高的供應商混搭**：

```
檢索 baseline：本機 SQLite（零費用、毫秒級）
   + Embedding（選配）：Voyage AI `voyage-4-large`（VOYAGE_API_KEY）或本機 M5 `bge-m3`
   + Rerank（選配）：Voyage AI `rerank-2.5`（VOYAGE_API_KEY）
   + Chat 生成：本機 Apple M5 llama.cpp `qwen2.5-32b`（COUNCIL_RAG_BASE_URL=http://127.0.0.1:8080/v1）
                或雲端 OpenRouter（COUNCIL_RAG_BASE_URL=https://openrouter.ai/api/v1）
```

這套混搭策略在本專案已經實際驗證過：
- OpenRouter 沒有提供 embedding 模型時，不影響繼續用它跑 chat（`nemotron-3.5-lightning:free`），同時把 embedding／rerank 切到 Voyage AI 比較。
- 本機弱 CPU 跑不動 LLM 時，仍可在同一台機器上跑完 `ingest`、`search`、`eval --mode retrieval` 與 81 個單元測試，等切到 Apple M5 或雲端 endpoint 再跑 `eval --mode full`。

**混搭時的唯一注意事項**：因為不同供應商的 OpenAI-compatible 實作常有細微差異（例如 Voyage `/embeddings` 送 `encoding_format="float"` 會回 400、部分本機端點不支援 `response_format={"type":"json_object"}`），客戶端程式碼要做好容錯降級，並把每個元件實際使用的 `model` 與 `endpoint` 都寫進評測報告。

## 25.5 作法改進

1. **支援 `.env.local` 讀取提醒與啟動診斷**：新增一個簡短的設定檢查（如 `council_rag doctor`），不印出金鑰明碼，只顯示「已設定／未設定」與測試端點連通性，減少切換本機／雲端時的設定錯誤。
2. **多組模型預設 Profile**：在文件或 shell wrapper 中整理常見組合（如 `local-m5-32b`、`openrouter-free`、`voyage-compare`），切換測試時只需改一個設定檔名而不必每次手動重貼四個環境變數。
3. **補齊報告中的跨供應商快照**：若未來把混合檢索或雲端 rerank 正式接進 `ask()`，將 `embedding_model` 與 `rerank_model` 一併記錄進 `eval/reports/*.json` 的 `config` 區塊，維持端到端可重現性。

## 本章重點

- 雲端適合無狀態、吃 GPU 的推論元件（chat、embedding、rerank）；資料快照、切段、SQLite 索引與評測裁判則應留在本機可控環境。
- 所有金鑰與端點透過環境變數注入，報告只記 `endpoint` 與 `model`，永不留存金鑰。
- 透過 OpenAI-compatible 介面與獨立接縫，可以自由混搭不同供應商（例如本機 SQLite＋Voyage embedding/rerank＋本機或 OpenRouter chat），避免單一供應商綁定。
- 混搭時要針對各供應商的協議小差異（如 `response_format`、`encoding_format`、429 限流）做顯式容錯處理。

## 練習

1. 打開 `council_rag/config.py` 與 `scripts/compare_retrievers.py`，比較兩處讀取 API key 的環境變數名稱與優先順序；如果在同一個 shell 同時設了 `OPENROUTER_API_KEY` 與 `VOYAGE_API_KEY`，呼叫 Voyage 時會拿到哪一把？
2. 設計三組適合不同預算與隱私需求的部署組合（例如「全離線零預算」「公開資料最佳品質」「企業內部機密資料」），分別填入 DB、檢索、Embedding、Rerank、Chat 的具體選擇。
3. 說明為什麼在本專案 `README.md` 強調「評測報告會記錄模型名稱與 endpoint，不同模型的分數不可混用比較」；舉一個混比會誤導工程決策的具體例子。

<details>
<summary>參考解答</summary>

1. **`config.py` vs `compare_retrievers.py` 的 API Key 讀取順序**：
   - `council_rag/config.py` 只讀單一變數 `COUNCIL_RAG_API_KEY`（給 `ask` / `eval --mode full` 的 chat endpoint 使用）。
   - `scripts/compare_retrievers.py`（第 264–273 行）先看 `--base-url` 的主機名：若結尾為 `voyageai.com`，**只讀 `VOYAGE_API_KEY`**；否則依序讀取 `OPENROUTER_API_KEY` → `COUNCIL_RAG_API_KEY` → `VOYAGE_API_KEY`。
   - 因此同時設定 `OPENROUTER_API_KEY` 與 `VOYAGE_API_KEY` 時，呼叫 `https://api.voyageai.com/v1` 會精準拿到 **`VOYAGE_API_KEY`**，不會誤送 OpenRouter 金鑰。
2. **三組不同預算與隱私需求的部署組合範例**：
   - **全離線零預算**：本機 SQLite（關鍵字＋錨點）＋ 不開 embedding／rerank（或 M5 本機 `bge-m3`）＋ 本機 Apple Silicon `llama.cpp`（Qwen2.5-32B / Qwen3 Q4）。
   - **公開資料最佳品質**：本機 SQLite 關鍵字＋Voyage `voyage-4-large` 加權 RRF＋Voyage `rerank-2.5`＋雲端頂級推理模型（如 Claude / Gemini / GPT 旗艦 API）。
   - **企業內部機密資料**：內網 SQLite／PostgreSQL（含 ACL）＋ 內網自架 GPU 跑開源 `bge-m3`／`bge-reranker-v2-m3` ＋ 內網 vLLM／llama.cpp 託管開源大模型（同時 `domain.json` 鎖死 `allow_cloud=false`）。
3. **混比不同模型分數誤導決策的具體例子**：
   - 假設團隊先用本機 `Qwen2.5-7B` 跑 `prompt-v1` 得到 **1/7**，接著「同時」把 `prompt` 改成 `v4` 又把模型換成雲端旗艦模型拿到 **6/7**；如果報告沒有區分模型，團隊會誤以為是 `prompt-v4` 帶來了 +5/7 的奇蹟，結果把它部署回本機 7B 才發現品質崩跌。正確做法是固定模型只比較 prompt，或固定 prompt 只比較模型。

</details>
