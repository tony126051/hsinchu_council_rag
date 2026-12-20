# 第 24 章 測試策略

> 對應大綱 24.1–24.4。RAG 系統裡有非決定性的 LLM 與外部 API，很多人因此乾脆不寫自動化測試，只靠手動問幾題「看起來還不錯」就上線。
> 本章整理如何把測試切開——讓 90% 的工程邏輯不花一毛錢、不連外網、幾秒內跑完 81 個自動化測試，把昂貴的真實模型留給有版本紀錄的評測。

## 24.1 單元測試 vs 契約測試

把 RAG 管線拆乾淨後，絕大多數元件其實都是**100% 決定性的純函式或本地 SQLite 操作**，非常適合用傳統軟體工程方式測透。

本專案 `tests/` 目錄目前共有 10 支測試檔、**81 passed**，分為兩大類：

| 類型 | 測試檔案 | 驗證重點 |
|---|---|---|
| **單元測試** | `test_text.py`、`test_chunker.py`、`test_terms.py`、`test_search.py`、`test_ingest.py`、`test_config.py` | 正規化（NFKC、標點、空白）、長文切段與短裁示不濾、`chunk-v3` 標題入索引、冪等重跑、保護詞權重、`scope_query` 錨點、`diversify()` 上限 |
| **契約與流程測試** | `test_contracts.py`、`test_domain.py`、`test_answer.py`、`test_eval.py` | 合法／非法 manifest、chunk 與 answer schema、Domain Pack 載入與覆寫、V1–V6 每個錯誤分支、CLI 結束碼與 `--json` stderr 格式 |

特別留意規格第 9 節的要求：**每個契約檢查都要同時寫「合法」與「非法」案例**。只測正常路徑永遠發現不了驗證器是不是形同虛設。

## 24.2 假模型與 Fixed Fixtures：不燒錢也能測完整流程

測試 `ask()` 與 `eval --mode full` 時，不該每次 `pytest` 都真的呼叫本機 32B 或雲端 API——那樣既慢、又不穩定、還會燒錢。

本專案的做法是**依賴注入（dependency injection）**：`ask()` 與 `run_eval()` 都接受任何實作 `.complete(messages) -> str` 的 `client` 物件。在 `tests/test_answer.py` 與 `tests/test_eval.py` 中，用幾行程式碼的 **FakeClient（假模型）** 精準模擬所有線上最難重現的異常路徑：

- 正常回傳合法 JSON 與有效引用 → 驗證後端自動補齊原文、連結、頁碼與日期排序。
- 回傳不存在的 `chunk_id`（V2）→ 驗證自動附錯誤訊息重試一次；第二次再錯則拋 `AnswerValidationError`（CLI 結束碼 5）。
- 用逐字稿硬標 `formal_decision`（V3）→ 驗證移除該主張、降為 `partial` 並寫入 `warnings`。
- `insufficient` 卻夾帶 `claims`（V4）、主張內含 URL（V5）、非法 JSON（V1）→ 逐一驗證攔截。
- 拋出 `ModelError("model_unavailable", ...)`（逾時／斷線）→ 驗證 CLI 回結束碼 4、不降級成猜答。
- `refine` 第二輪回傳壞 JSON → 驗證安全吞掉錯誤並保留第一輪已驗證答案。

搭配 `tests/fixtures/` 裡的小型假資料（2 份文件、2 場會議、約十餘筆片段），整合測試可以完整走過 `ingest → search → ask → eval`。**唯一鐵律**（母規格第 4 節）：fixture 一律標明來源，**永遠不得混充真實資料或當作 demo 實績**。

## 24.3 Self-Test Embedder：驗證管線，不代表語意品質

比較檢索腳本 `scripts/compare_retrievers.py` 往往需要雲端 API key 或本機 embedding 模型，這會讓沒有金鑰的開發者（或 CI 環境）連腳本有沒有語法錯誤都測不到。

本專案設計了一個決定性的 `SelfTestEmbedder`（`--self-test`）：

```python
class SelfTestEmbedder(Embedder):
    """確定性的字元 n-gram 雜湊向量：只驗證流程，不代表語意檢索品質。"""
    DIM = 256
```

它把字元 1-gram 與 2-gram 用 MD5 雜湊進 256 維向量並正規化，零網路、零模型、毫秒級跑完快取寫入、餘弦排序、`diversify()`、RRF 融合與報表輸出。

**使用時必須掛上醒目警語**：`--self-test` 驗證的是「管線沒炸、快取與指標計算正確」，它產出的命中率**完全不代表真實語意 embedding 的品質**，絕不可把 `--self-test` 分數寫進比較結論。

## 24.4 Clean-Room：沒有開發環境也能重現

很多專案在開發者自己筆電上全都綠燈，換一台乾淨機器就跑不動——原因通常是依賴了忘記進版控的本機檔案、手動建過的 `var/council.db`、全域安裝的套件，或藏在環境變數裡的預設路徑。

`scripts/clean_room.sh` 用最誠實的方式抓出這些隱藏依賴：
1. 用 `mktemp -d` 建立一個全新暫存目錄（結束時自動 `rm -rf`）。
2. 只複製專案宣稱必要的檔案（`council_rag/`、`pipeline/`、`eval/`、`tests/`、`pyproject.toml`、`data/manifest.json`、`data/case.json`、原始切片）——**故意不複製 `var/` 與既有 `chunks.jsonl`**。
3. 在暫存目錄建立全新 `.venv`，只裝 `pytest`。
4. 依序執行三關：
   - `.venv/bin/python -m pytest -q`
   - `.venv/bin/python -m council_rag ingest --manifest data/manifest.json`（從零重建 DB 與 `chunks.jsonl`）
   - `.venv/bin/python -m council_rag eval --set eval/questions.jsonl --mode retrieval`

只要 `clean_room.sh` 跑過並印出 `clean-room OK`，就能確信任何拿到 repo 的人都能照 `README.md` 重現整套檢索系統。

## 24.5 作法改進

1. **將 `domains/` 與 `audit_questions.py` 納入 `clean_room.sh`**：目前 `clean_room.sh` 複製了 v0.1 的必要檔案，尚未包含 `domains/` 與 `scripts/audit_questions.py`；補入後可在乾淨環境一併驗證 Domain Pack 與題本稽核。
2. **加入 `compare_retrievers.py --self-test` 到自動化測試**：在 `pytest` 或 CI 中跑一次 `--self-test`，確保比較腳本不會因主程式介面調整而悄悄壞掉。
3. **為 `ingest` 補上「單檔毀損隔離」測試**：驗證 manifest 裡有 1 份檔案 sha256 不符時，其餘合法文件仍正常入庫，且 CLI 準確回傳結束碼 3 並列出失敗檔名。

## 本章重點

- RAG 不是不能自動化測試：把 LLM 隔在 `.complete()` 介面外，就能用單元測試＋契約測試＋假模型在幾秒內覆蓋 90% 的工程邏輯（本專案 81 passed）。
- 假模型最適合拿來測線上最難穩定重現的失敗路徑（無效引用、提案當決議、逾時、重試一次後仍失敗）。
- `--self-test` 雜湊向量只驗管線通不通，不可當成語意檢索實績；fixture 不可混充真實案例成績。
- `scripts/clean_room.sh` 是檢查隱藏本機依賴與可重現性的終極照妖鏡。

## 練習

1. 執行 `.venv/bin/python -m pytest -q` 與 `bash scripts/clean_room.sh`，記錄各自耗時，並檢查 `clean_room.sh` 目前漏掉了哪個 v0.2 新增的目錄。
2. 閱讀 `tests/test_answer.py`，找出假模型如何模擬「第一次回傳無效引用、第二次修正成功」的測試，再仿寫一個測試「第一次回傳 `formal_decision` 但只引用逐字稿，驗證降級為 `partial` 且不觸發重試」。
3. 執行 `.venv/bin/python scripts/compare_retrievers.py --self-test`，觀察它在 `var/` 產生了哪個快取檔案，並說明為什麼它不應該被算成真實 embedding 評測結果。

<details>
<summary>參考解答</summary>

1. **`pytest` vs `clean_room.sh` 實跑觀察與漏掉的 v0.2 目錄**：
   - `pytest -q` 約 1 秒內跑完（81 passed）；`scripts/clean_room.sh` 建新 venv、安裝 pytest、跑測試＋從零 `ingest`＋跑 `eval --mode retrieval` 約數秒至十餘秒（視 `uv` 快取而定）。
   - **漏掉的 v0.2 目錄**：看 `scripts/clean_room.sh` 第 9 行，只複製了 `council_rag`、`pipeline`、`eval`、`tests`、`pyproject.toml` 與單案 `data/`，**尚未複製 `domains/` 與 `scripts/audit_questions.py`**（因此 clean-room 目前還未在乾淨環境中驗證 `--domain hsinchu-council` 的 CLI 路徑）。
2. **仿寫 V3 降級且不觸發重試的假模型測試（`tests/test_answer.py` 風格）**：
   - 核心設計：給 `FakeClient` 一個只含 1 筆回覆的佇列（若觸發第 2 次呼叫就會拋錯或計數 `calls > 1`），該筆回覆把 `doc_type="transcript"` 的片段標成 `formal_decision`、狀態為 `answered`、`missing=[]`。
   - 斷言：① `client.calls == 1`（因為 V3 是就地修剪降級，不拋 `AnswerValidationError`，所以不會重試）；② `out.status == "partial"`；③ `out.claims == []`；④ `out.missing` 與 `out.warnings` 均包含「缺少正式議事紀錄佐證」。
3. **`--self-test` 產生的快取檔案與為何不代表語意品質**：
   - 會在 `var/` 產生 **`var/embeddings-self-test.json`**。
   - 它實測單案結果為 `embedding 3/7`、`hybrid 4/7`，因為只是將字元 1-gram／2-gram 做 MD5 雜湊投射到 256 維向量，僅測字元重疊且含雜湊碰撞，不具備任何語意理解能力，只用於無金鑰時驗證管線流程。

</details>
