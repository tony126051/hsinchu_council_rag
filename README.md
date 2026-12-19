# 新竹縣議會通學安全追蹤 RAG

以新竹縣議會公開逐字稿與議案資料為基礎，回答單一議題（v0.1：新豐鄉松林國小周邊通學與人行安全）從提案、縣府回應到正式議決的進展，每個主張都可回查原文。

- 規格：`hsinchu-council-rag-spec-v0.1.md`（母規格）、`hsinchu-council-rag-impl-spec-v0.1.md`（實作）
- 架構：`ARCHITECTURE.md`　進度：`ROADMAP.md`
- 執行方式：本機 CLI（Python 3.12+，執行期零第三方依賴）

## 快速開始

```bash
# 1. 環境（二選一）
python3 -m venv .venv && . .venv/bin/activate
# 或：uv venv .venv

# 2. 開發依賴（pytest；pyarrow 只有重建原始快照時需要）
pip install -e ".[dev]"
# 或：uv pip install --python .venv/bin/python -e ".[dev]"

# 3. 匯入資料（manifest 已凍結在 data/manifest.json）
python -m council_rag ingest --manifest data/manifest.json

# 4. 檢索
python -m council_rag search --case hsq-songlin --top-k 8 "松林國小 通學步道 施工"

# 5. 回答（需要模型，見下節）
python -m council_rag ask --case hsq-songlin "松林國小周邊通學步道，從 2024 到 2025 發生了什麼？"

# 6. 評測（retrieval 模式不需要模型）
python -m council_rag eval --set eval/questions.jsonl --mode retrieval
```

重跑 `ingest` 是冪等的：相同 manifest 不會新增重複片段。

## 模型設定

`ask` 與 `eval --mode full` 需要一個 OpenAI-compatible endpoint：

```bash
export COUNCIL_RAG_BASE_URL=http://127.0.0.1:11434/v1   # 例：Ollama
export COUNCIL_RAG_MODEL=qwen2.5:7b
export COUNCIL_RAG_TIMEOUT=600                           # 預設 600，可依機器調整
export COUNCIL_RAG_API_KEY=                              # 雲端服務才需要
```

- 介面與模型無關：local 或雲端都只要改環境變數。
- 本機建議（Mac Pro 5,1／32GB）：用 llama.cpp 或 Ollama 跑 7B–8B 的 Q4 量化模型；舊版 macOS 不支援 Ollama 時用 llama.cpp。舊 CPU 速度慢，請把 `COUNCIL_RAG_TIMEOUT` 設到 600 秒以上。
- 雲端：填服務的 base URL／model／key。資料是公開議事紀錄；評測報告會記錄模型名稱與 endpoint，不同模型的分數不可混用比較。
- `ingest`、`search`、`eval --mode retrieval` 不需要模型。

## 專案結構

```
council_rag/           CLI、Domain Pack 載入、SQLite、契約驗證、共用型別
pipeline/ingest/       manifest 驗證、來源轉接、切段、冪等匯入
pipeline/retrieval/    詞彙抽取、評分排序、跨場覆蓋
pipeline/answer/      提示契約、模型客戶端、V1–V6 驗證、輸出
eval/                  題目集、執行器、指標、報告、人工核對
domains/               Domain Pack：詞表、prompt、驗證政策、題目集、db
data/                  manifest、原始切片、chunks.jsonl
scripts/               export_case_snapshot.py、export_year_snapshot.py、draft_questions.py、
                       audit_questions.py、compare_retrievers.py、demo.sh、clean_room.sh
docs/                  RAG 手冊大綱與章節
tests/                 單元與契約測試（fixture 不是實績）
var/                   SQLite 與 embedding 快取（不進版控）
```

## Domain Pack（套用到新場景）

場景相關的設定集中在 `domains/<id>/domain.json`：檢索詞表與錨點、prompt 覆寫、
答案驗證政策、評測題目集、資料 manifest。程式碼保持通用，新場景不必改 Python。
格式與範例見 `domains/README.md`。

```bash
# 用 Domain Pack 跑（--domain 可給 id、目錄或 domain.json 路徑）
python -m council_rag --domain hsinchu-council eval --mode retrieval
python -m council_rag --domain hsinchu-council ingest        # manifest 來自 pack
python -m council_rag --domain my-domain ask --case my-case "問題"

# 2024 年度語料（獨立 DB var/council-2024.db；manifest、題目集、db 都來自 pack）
python -m council_rag --domain hsinchu-council-2024 eval --mode retrieval
python -m council_rag --domain hsinchu-council-2024 search --case hsq-2024 "通學步道"

# 不帶 --domain 時與舊版相同：沿用 data/case.json 與內建 prompt
```

題目集：`eval/questions.jsonl` 是凍結的 10 題基準；`eval/questions-v2.jsonl` 是 21 題
擴充版（新增 9 題有答案、2 題證據不足）。用稽核工具檢查 gold ID、題型組成與重複：

```bash
python scripts/audit_questions.py --questions eval/questions-v2.jsonl
```

## 資料與署名

- 逐字稿與議案：歐噴資料庫（openfun/tw-cc-data），CC BY 4.0；原始來源為新竹縣議會與新竹縣政府的公開資料。
- 議事錄 PDF 的重用條件未明：本專案只保留來源連結與本機快照，不重散布原檔。
- 原始快照可由 `scripts/export_case_snapshot.py` 從上游 parquet 重建（需 pyarrow）。

## 延伸實驗：embedding 檢索比較

在相同 10 題上比較關鍵字 baseline 與 embedding 檢索（Top-8 完整證據命中）：

```bash
export OPENROUTER_API_KEY=...
python scripts/compare_retrievers.py \
    --base-url https://openrouter.ai/api/v1 \
    --model nvidia/nemotron-3.5-embed-8b

# Voyage AI（雲端；金鑰可用 VOYAGE_API_KEY，勿加 --dimensions，預設 1024 維）
# 免費層 3 RPM／10K TPM：加上 --batch 8 --pause 21 避免 429
export VOYAGE_API_KEY=...
python scripts/compare_retrievers.py \
    --base-url https://api.voyageai.com/v1 \
    --model voyage-4 --batch 8 --pause 21

# 沒有金鑰時只驗證流程（向量是字元 n-gram 雜湊，分數不具語意意義）：
python scripts/compare_retrievers.py --self-test
```

向量會快取在 `var/embeddings-*.json`，重跑不重複呼叫。舊 CPU 上很慢：本機 `bge-m3` 實測約 3.9 tokens/s（全量約 6 小時），建議用 GPU 或雲端 endpoint。

## 測試

```bash
python -m pytest -q
```

測試不依賴外部模型服務（使用假模型）。

## 已知限制（v0.1）

- 檢索是關鍵字 baseline：同義說法可能漏召回。發言者姓名已納入索引（chunk-v2）並視為受保護詞，但與問題用詞完全不同的證據仍可能漏掉。目前 Top-8 完整證據命中 6/7。
- 正式決議只認 `minutes`／`bill` 證據；只有逐字稿時會降為 `partial` 並說明缺口。
- 回答品質取決於模型；在慢速 CPU 上請預留較長逾時。
- 7B local 模型實測：引用全部有效，但回答常不完整（full 評測 7 題可答題中只有 1 題完整正確）；細節見 `eval/reports/` 與 `ROADMAP.md`。
