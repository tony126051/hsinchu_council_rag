# 第 28 章 一題的完整旅程

> 對應大綱第 28 章。前面談了每個元件的原理與決策，本章直接拿本專案真實通過的跨場題 **Q07**，從使用者鍵入問題那一毫秒開始，一步一步追蹤它經過詞彙抽取、SQLite 檢索、跨場多樣化、提示組裝、模型生成、V1–V6 驗證、第二輪查證，直到產出可回查原文的最終 JSON。

## 起點：使用者提問（Q07）

```bash
python -m council_rag ask --case hsq-songlin \
  "工務處對松林國小工程的回應，11/17 與 11/18 各提到哪些後續處理？"
```

這是一題典型的**跨場追蹤題**：答案分散在 `2025-11-17` 與 `2025-11-18` 兩場定期會的工務處長戴志君答覆中（`t0010-0010` 與 `t0040-0040`），要求同時涵蓋兩天提出的 4 項後續處理。

## 第 1 步：正規化與錨點檢查（`scope_query`）

1. `council_rag/text.py` 的 `normalize()`（`norm-v1`）將全形轉半形、標點轉空白、收斂連續空白：
   `工務處對松林國小工程的回應 11 17 與 11 18 各提到哪些後續處理`
2. `pipeline/retrieval/search.py` 的 `scope_query()` 檢查查詢裡是否已有案件錨點詞（`case.json` 的 `松林國小`）。因為問題已經直接提到 `松林國小`，不需要補錨點，維持原查詢進入下一步。

## 第 2 步：查詢詞彙抽取（`terms-v1`）

`pipeline/retrieval/terms.py` 的 `extract_terms()` 先抽受保護詞（權重 100），再把剩餘中文段切 2–4 字滑動 n-gram（權重 2/3/4），濾掉純停用字後最多取前 40 個：

- **受保護詞（weight = 100）**：`松林國小`
- **4-gram（weight = 4）**：`後續處理`、`工務處對`、`工程的回`、`提到哪些`…
- **2–3-gram（weight = 2–3）與數字**：`工程`、`處理`、`11`、`17`、`18`…

## 第 3 步：SQLite 候選召回與計分

1. `db.candidate_chunks()` 鎖定 `documents.case_id = 'hsq-songlin'`，用 `instr(c.search_text, ?) > 0` 撈出命中任一詞彙的候選片段：共 **193 筆候選**，涵蓋 **3 場會議**（`2024-05-17`、`2025-11-17`、`2025-11-18`）與 2 件議案。
2. Python 端逐筆計算 `score = Σ (min(tf, 5) × weight)`，平手依 `(meeting_date, chunk_id)` 升冪排序。

## 第 4 步：跨場覆蓋（`diversify`）

因為候選來自 3 場會議（≥ 2 場），`pipeline/retrieval/diversify.py` 啟動每場上限 `ceil(8 / 2) = 4` 筆，選出最終 **Top-8**：

| Rank | Score | 日期 | 發言者 | 型別 | `chunk_id` | 角色 |
|---|---|---|---|---|---|---|
| 1 | 212 | 2025-11-17 | 戴志君 | `transcript` | `hsq-20-r6-20251117-am-transcript:t0010-0010` | **Gold #1（11/17 回應）** |
| 2 | 210 | 2024-05-17 | 吳傳地 | `transcript` | `hsq-20-r3-20240517-am-transcript:t0168-0168` | 同校其他議題干擾 |
| 3 | 202 | 2024-05-17 | 吳傳地 | `transcript` | `hsq-20-r3-20240517-am-transcript:t0023-0023` | 校舍擴建干擾 |
| 4 | 114 | 2025-11-17 | 吳傳地 | `transcript` | `hsq-20-r6-20251117-am-transcript:t0009-0009` | 11/17 質詢上下文 |
| 5 | 112 | `None` | `None` | `bill` | `bill-hsq-66eaa944-278177:t0000-0000` | 鄰近路口議案 |
| 6 | 106 | 2025-11-18 | 戴志君 | `transcript` | `hsq-20-r6-20251118-am-transcript:t0040-0040` | **Gold #2（11/18 回應）** |
| 7 | 106 | 2025-11-18 | 何智達 | `transcript` | `hsq-20-r6-20251118-am-transcript:t0041-0041` | 11/18 質詢上下文 |
| 8 | 102 | 2024-05-17 | 吳傳地 | `transcript` | `hsq-20-r3-20240517-am-transcript:t0059-0059` | 2024 號誌質詢 |

兩段 gold 分別落在 Rank 1 與 Rank 6，檢索判定 **hit**。注意其中同時混入 3 筆 2024 舊議題與 1 筆議案干擾片段，考驗下一步生成端的取捨能力。

## 第 5 步：提示組裝與第一輪生成

`build_messages()` 將 8 筆證據依 `<evidence id="...">` 格式封裝，顯式標上 `日期`、`發言者`、`文件型別`、`來源頁碼`、`原文`，以 `temperature=0`、`response_format={"type": "json_object"}` 送給本機 Apple M5 上的 `qwen2.5-32b-instruct-q4_k_m`（`prompt-v4`）。

## 第 6 步：V1–V6 驗證

第一輪輸出回來後，`pipeline/answer/validate.py` 依序執行六道閘門：
- **V1**：合法 JSON，`status` 與 `claims[].type` 皆在允許集合內。
- **V2**：所有 `citation_ids`（`t0010-0010`、`t0040-0040`）皆非空且屬於本次 Top-8 ID 集合。
- **V3**：所有主張皆標為 `agency_response`（沒有誤拿逐字稿標 `formal_decision`），0 筆被移除。
- **V4**：狀態與 `claims`／`missing` 一致。
- **V5／V6**：主張內無網址、字數皆在 500 字內。

（若是 7B 或 32B 單輪 `prompt-v3`，在這一輪常會漏掉 `t0040` 尾段的「國土署 11 月 28 日查核」或 `t0010` 的「施工前說明會」。）

## 第 7 步：第二輪查證（Refine / Critic）

`pipeline/answer/service.py` 的 `_refine()` 拿著「原問題 ＋ Top-8 原文 ＋ 第一輪答案摘要（每則截短至 300 字）」，請模型再檢查一遍是否有遺漏的日期、單位或後續處理：
- 第二輪補足了遺漏的「提案前與施工前說明會」與「國土署 11 月 28 日查核」。
- `_one_refine()` 同樣先過 V1–V6，再由 `_merge_extra()` 合併進已驗證的主張清單（不重複加入完全相同字串）。

## 第 8 步：後端補齊引用與時間排序

模型完全不需要也不被允許輸出 URL 或頁碼。`ask()` 用 `db.chunks_by_ids()` 從 SQLite 查出被引用到的兩筆片段，補齊 `source_url`、`source_page`（`1245-1246`）、`printed_page`（`1142-1143`）與 `excerpt`（原文全文），並依最早引用日期排成時間順序（`2025-11-17` → `2025-11-18`）：

```json
{
  "claims": [
    {
      "type": "agency_response",
      "text": "11/17 戴志君提到，公所應針對現場車道線進行處理，並要求公所趕快把正確的車道線做處理。",
      "citation_ids": ["hsq-20-r6-20251117-am-transcript:t0010-0010"]
    },
    {
      "type": "agency_response",
      "text": "11/17 戴志君提到，縣府會要求各鄉鎮市公所在提案前和施工前都要進行說明會，讓民眾了解未來的變化，並即時反饋意見。",
      "citation_ids": ["hsq-20-r6-20251117-am-transcript:t0010-0010"]
    },
    {
      "type": "agency_response",
      "text": "11/18 戴志君提到，公所應趕快把正確的標誌標線放在正確的位置上……國土署也確認了11月28日會下來進行查核。",
      "citation_ids": ["hsq-20-r6-20251118-am-transcript:t0040-0040"]
    }
  ]
}
```

## 第 9 步：人工核對與報告封存

在 `eval/reports/20261218T182817_0800-full.json` 與核對紀錄 `eval/reviews/20261218T182817_0800-full.md` 中，Q07 的四個期望要點（11/17 車道線、提案與施工前說明會；11/18 修正標誌標線、國土署 11/28 查核）全數到齊，引用皆指向對應日期原文，判定 **pass**——但同時也留下一個可持續改進的細節：critic 附帶的 `missing` 讓這題的 `status` 從 `answered` 降成了 `partial`，正好成為下一版改進的具體線索。

## 本章重點

- 一題看似簡單的問答，背後由 9 個分工明確的步驟接力完成，每一層都可單獨檢視中間產物。
- `diversify()` 把 11/18 的 `t0040` 保在 Top-8 內；V1–V6 守住引用與決議資格；`prompt-v4` 單輪 critic 補回次要細節；SQLite 負責最後補上不可篡改的原文與來源連結。
- 把真實輸出攤開對照每一步，連「答對卻被多餘 `missing` 降成 `partial`」這類細微缺陷都無所遁形。

## 練習

1. 跑一次 `.venv/bin/python -m council_rag search --case hsq-songlin --json "2025 年 11 月施工爭議中，吳傳地與何智達各質疑什麼？"`，照本章第 1–4 步的格式寫出 Q06 的檢索旅程，特別觀察 `scope_query` 怎麼改變排名。
2. 查閱 `eval/reports/20261218T182817_0800-full.json` 裡 Q07 的 `missing` 欄位，看看是什麼內容讓它在答齊 4/4 要點後仍被標成 `partial`。
3. 挑一題拒答題（Q09），比對它在 `20261218T182817_0800-full.json`（v4，pass）與 `20261218T205001_0800-full.json`（v6，fail）兩次旅程中，究竟在哪一步分道揚鑣。
