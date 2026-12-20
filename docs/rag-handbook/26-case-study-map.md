# 第 26 章 新竹縣議會案例地圖

> 對應大綱 26.1–26.3。前面三部談了所有通則與技術，本章把鏡頭拉回本專案本身，完整攤開新竹縣議會案例的資料規模、目錄分工與端到端資料流，作為日後閱讀或複用程式碼的總地圖。

## 26.1 資料規模與組成

本專案目前包含兩套真實公開資料集，分別對應「單案精細驗證（v0.1）」與「年度全縣語料壓力測試（v0.2）」，原始資料皆取自歐噴資料庫（`openfun/tw-cc-data`，CC BY 4.0，新竹縣子集）。

### 1. 單案基準：`hsq-songlin`（新豐鄉松林國小周邊通學與人行安全）

凍結於 `data/manifest.json`（5 份文件 → 504 片段，時間跨度 `2024-05-17` 至 `2025-11-18`）：

| `doc_id` | 型別 | 日期 | 說明 |
|---|---|---|---|
| `bill-hsq-943ab693-268296` | `bill` | `null` | 交通旅遊類乙8號：松林街、康泰路口紅綠燈號誌（議決：無法執行） |
| `bill-hsq-66eaa944-278177` | `bill` | `null` | 交通旅遊類乙417號：康樂路、尚仁街、明新一街綠底白條紋行穿線與小綠人 |
| `hsq-20-r3-20240517-am-transcript` | `transcript` | `2024-05-17` | 第 20 屆第 3 次定期會上午質詢（吳傳地質詢文林街／學府路口號誌無下文） |
| `hsq-20-r6-20251117-am-transcript` | `transcript` | `2025-11-17` | 第 20 屆第 6 次定期會上午質詢（吳傳地質疑庇護步道施工、戴志君說明 2,900 萬與後續改善） |
| `hsq-20-r6-20251118-am-transcript` | `transcript` | `2025-11-18` | 第 20 屆第 6 次定期會上午質詢（何智達質疑實體人行道被拆除、戴志君說明國土署 11/28 查核） |

搭配詞表 `data/case.json`：1 所學校錨點（`松林國小`）、10 條路段、3 個案號、2 組人工同義詞（`通學步道` ↔ `庇護步道／兒童步道`；`人行道` ↔ `人行環境`）。

### 2. 2024 年度語料：`hsq-2024`（`domains/hsinchu-council-2024/`）

凍結於 `data/manifest-2024.json`、寫入獨立資料庫 `var/council-2024.db`（約 13 MB）：
- **1,883 份文件**：35 場逐字稿（`transcript`）、17 份會議摘要（`other`）、1,831 筆議案（`bill`，上游多無日期欄位）。
- **5,143 個片段**（`chunk-v3` 含標題與發言者索引）。
- **93 題評測集**（`eval/questions-2024.jsonl`：單場 84、跨場 5、證據不足 4，gold 涵蓋 30 場會議）。

## 26.2 目錄結構與責任分層

從第一天開工起，專案目錄就按職責切乾淨，與開發期的五角色分工（Agent A/B/C/D ＋ Integrator）一一對應：

```
hsinchu_council_rag/
├── council_rag/                 # 共用層與 CLI 入口（Integrator）
│   ├── cli.py                   # ingest / search / ask / eval 參數與結束碼
│   ├── config.py                # 環境變數與預設路徑
│   ├── contracts.py             # manifest / chunk / answer 契約驗證
│   ├── db.py                    # SQLite schema（meta / documents / chunks）
│   ├── domain.py                # Domain Pack 載入器（v0.2）
│   ├── models.py                # Document / Chunk / SearchHit dataclass
│   └── text.py                  # norm-v1 文字正規化
├── pipeline/
│   ├── ingest/                  # 匯入層（Agent A）：manifest / adapters / chunker / service
│   ├── retrieval/               # 檢索層（Agent B）：terms / search / diversify
│   └── answer/                  # 回答層（Agent C）：client / prompt / validate / service / render
├── eval/                        # 評測層（Agent D）：questions*.jsonl / runner / metrics / reports / reviews
├── domains/                     # 場景設定層（v0.2）：hsinchu-council / hsinchu-council-2024
├── data/                        # manifest*.json、case.json、chunks.jsonl、raw/（原始切片）
├── scripts/                     # 快照匯出、題目草擬與稽核、檢索比較、demo、clean_room
├── docs/                        # RAG 手冊大綱與全文（docs/rag-handbook/）
├── tests/                       # 81 個免模型單元與契約測試（含 fixtures/）
└── var/                         # 本機 SQLite（council.db / council-2024.db）與 embedding 快取（不進版控）
```

## 26.3 端到端資料流

整套系統沒有背景 daemon、沒有外部資料庫服務，所有操作都在單一 Python 程序內完成：

```
上游 parquet (openfun/tw-cc-data)
   │  scripts/export_case_snapshot.py（或 export_year_snapshot.py）
   ▼
data/raw/*  +  data/manifest*.json（含 sha256 與 attribution）
   │  council_rag ingest（adapters → chunker[chunk-v3] → normalize[norm-v1]）
   ▼
data/chunks.jsonl  +  var/council*.db（SQLite：meta / documents / chunks）
   │
   ├──► council_rag search（scope_query → terms → instr 候選 → 計分 → diversify）
   │          │  Top-k SearchHit[]
   │          ▼
   ├──► council_rag ask（[可選 map] → prompt → OpenAIClient → V1–V6 → refine → DB 補引用 → render）
   │
   └──► council_rag eval（--mode retrieval 免模型 / --mode full 接模型）
              │
              ▼
        eval/reports/<timestamp>-<mode>.{json,md}  ──► 人工核對 ──► eval/reviews/<timestamp>-full.md
```

## 本章重點

- 本專案同時涵蓋小而精的單案基準（5 份文件、504 片段）與跨全年的大語料（1,883 份文件、5,143 片段），兩者共用同一套程式碼，靠 Domain Pack 與獨立 DB 切換。
- 目錄分層將共用契約、三段業務管線、獨立評測與場景設定徹底拆開，便於多人／多 Agent 平行協作。
- 從上游快照到最終評測報告，每一步都有雜湊與版本號串起，確保整個資料流可追蹤、可重建。

## 練習

1. 打開 `data/manifest.json` 與 `data/case.json`，找出哪兩個案號已經有完整原始 JSON 檔案入庫、哪一個案號只出現在詞表裡尚未收錄原檔。
2. 沿著 26.3 的資料流，列出若將 `pipeline/ingest/chunker.py` 升級到 `chunk-v4`，依序需要重跑哪幾個指令與腳本，才能確保 DB、評測集與報告完全一致。
3. 比較 `domains/hsinchu-council/domain.json` 與 `domains/hsinchu-council-2024/domain.json` 在這張案例地圖上各自指向哪些檔案與資料庫。

<details>
<summary>參考解答</summary>

1. **`data/manifest.json` 與 `data/case.json` 案號對照**：
   - **已收錄完整原始 JSON 檔案入庫（2 件）**：`交通旅遊類乙8號`（`bill-hsq-943ab693-268296`）與 `交通旅遊類乙417號`（`bill-hsq-66eaa944-278177`）。
   - **只出現在 `case.json` 詞表、尚未收錄原檔（1 件）**：`交通旅遊類乙68號`。
2. **將 `chunker.py` 升級到 `chunk-v4` 的完整重建與驗證順序**：
   - ① 更新 `pipeline/ingest/chunker.py` 的 `CHUNKER_VERSION = "chunk-v4"` 並補上 `tests/test_chunker.py` 單元測試。
   - ② 跑 `.venv/bin/python -m pytest -q` 確保單元與契約測試全綠。
   - ③ 重跑 `ingest` 重建 DB 與 `chunks.jsonl`（單案 `council_rag ingest --manifest data/manifest.json`、年度 `council_rag --domain hsinchu-council-2024 ingest`）。
   - ④ 跑 `scripts/audit_questions.py` 確認既有題本（`questions.jsonl`、`questions-v2.jsonl`、`questions-2024.jsonl`）所有 `gold_evidence_sets` ID 皆仍存在於新索引（若切段邊界改變則須先重標）。
   - ⑤ 跑 `eval --mode retrieval`（與必要時 `--mode full`）並跑 `scripts/clean_room.sh`，將新版本報告寫進 `ROADMAP.md`。
3. **兩個 Domain Pack 在案例地圖上的檔案對應**：
   - `domains/hsinchu-council/domain.json`：`case_file` → `data/case.json`、`manifest` → `data/manifest.json`、`questions` → `eval/questions.jsonl`、資料庫採預設 `var/council.db`。
   - `domains/hsinchu-council-2024/domain.json`：直接定義 `case_id="hsq-2024"`（無 `case_file`）、`manifest` → `data/manifest-2024.json`、`questions` → `eval/questions-2024.jsonl`、顯式指定獨立資料庫 `var/council-2024.db`。

</details>
