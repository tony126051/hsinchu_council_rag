# Roadmap 狀態

更新：2026-12-18
狀態：**v0.1 開發到此為止（2026-12-18）**；後續只剩 M2/M3 驗收與 v0.2 選配。
規格：`hsinchu-council-rag-impl-spec-v0.1.md`（定義）、`hsinchu-council-rag-spec-v0.1.md`（母規格）

## 里程碑

| 關卡 | 狀態 | 說明 |
|---|---|---|
| M0 選案與契約凍結 | **完成** | Tony 選定 A（松林國小）；manifest 凍結 5 份文件；契約 v0.1 定稿 |
| M1 平行開發 | **完成** | ingest／retrieval／answer／eval 與 CLI 可執行；64 測試；README、demo、clean-room 已驗證 |
| M2 接真資料 | **部分** | 真實資料已 ingest（504 片段）；retrieval 評測實跑；ask 真模型改在 Tony 的 Mac Pro 5,1（32GB）執行；三題煙霧測試待完成 |
| M3 驗收 | **未開始** | 需 M2 完成 |

## 模組狀態

| 模組 | 負責 | 狀態 | 備註 |
|---|---|---|---|
| manifest／原始快照 | A | 完成 | `data/manifest.json`、`data/raw/hsq-songlin/`、`scripts/export_case_snapshot.py` |
| ingest | A | 完成 | 5 份文件 → 504 片段；重跑冪等；sha256 驗證 |
| 檢索 baseline | B | 完成 | 受保護詞（含人名詞表）＋CJK n-gram＋instr；跨場上限；決定性排序 |
| 回答與引用 | C | 程式完成 | 提示契約、V1–V6、引用補齊；真模型分數未取得 |
| 評測 | D | 程式完成 | 10 題；retrieval 6/7；full 以假模型測試 |
| CLI | Integrator | 完成 | `ingest`／`search`／`ask`／`eval` |

## 評測現況

- 題目集：`eval/questions.jsonl`（4 單場、3 跨場、3 證據不足）。
- 檢索 Top-8 完整證據命中：**6/7（達 ≥6/7 門檻）**。
  - 未命中：Q06（以議員姓名提問）。已把發言者姓名納入索引（chunk-v2）並建立人名詞表（受保護詞），第一段 gold 已召回；第二段 gold（`t0039`）與問題幾乎沒有共同詞彙（問題講「施工爭議」，原文講「實體人行道被弄掉、占用車道」），關鍵字 baseline 無法區分同一發言者的不同段落，需語意檢索。
- 回答正確且引用支持（人工）：**未執行**，需可用的模型服務。
- 開發機（Linux，CPU 無 AVX2）實測：`gemma3:270m` 在 top-k 4、逾時 600 秒下耗時 3 分 19 秒，兩次嘗試皆 `invalid_schema`（模型原樣抄出 schema 範例字串）；`qwen2.5:1.5b` 無回應；更大的模型在此機器不實用。結論：full 評測留到 Mac Pro 5,1／32GB 上以 7B–8B local 模型執行。
- 拒答、無效引用、提案當決議：full 模式程式已測（假模型），真模型未跑。
- Embedding 比較（同一組 10 題，腳本 `scripts/compare_retrievers.py`）：
  - OpenRouter 目前沒有任何 embedding 模型：`nvidia/nemotron-3.5-embed-8b` 回 404、`qwen/qwen3-embedding-8b` 也不在清單中。
  - 本機 Ollama `bge-m3` 實測 3.9 tokens/s（4 片段／704 tokens／180 秒），全量 504 片段約需 6 小時，不實用。
  - 結論：需 GPU 或雲端 embedding endpoint 才能比較；v0.1 維持關鍵字 baseline。

## 決策紀錄

| 編號 | 決策 | 日期 |
|---|---|---|
| D1 | 案件：A 松林國小（`hsq-songlin`） | 2026-12-17 |
| D2 | **模型：local**。實際評測在 Tony 的 Mac Pro 5,1／32GB 上以 local 模型執行；開發機（Linux，CPU 無 AVX2）只跑 retrieval 與假模型測試 | 2026-12-18 |
| D3 | 會議紀錄授權：未明，只保留連結與本機快照 | 2026-12-17 |
| D4 | embedding：baseline 已達 6/7，v0.1 不加入。比較腳本已備妥（`scripts/compare_retrievers.py`，任何 OpenAI-compatible embeddings endpoint）；OpenRouter 無 embedding 模型、本機 CPU 太慢（bge-m3 3.9 tokens/s），待 GPU 或雲端 endpoint | 2026-12-18 |
| D5 | gold evidence：chunk ID，切段版本變更即重新標註 | 2026-12-17 |

## 下一步

1. 在 Mac Pro 5,1／32GB 上用 local 模型（llama.cpp／Ollama，7B–8B Q4；逾時預設 600 秒）跑 M2 三題煙霧測試（有答案、跨場、證據不足各一）。
2. 跑 `eval --mode full` 10 題，人工核對 `eval/reports/` 的核對清單。
3. M3 驗收與 demo。
4. 選配（v0.2）：~~把發言者姓名納入索引或人名詞表~~（已完成：chunk-v2＋人名詞表，Q06 第一段 gold 已召回）；Q06 第二段 gold 需語意檢索，有 GPU／雲端 embedding endpoint 時再跑 embedding 比較。
