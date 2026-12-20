# 第 29 章 短期改進

> 對應大綱第 29 章。短期改進的標準是：**不重寫核心架構、不破壞現有契約、每一項都能用既有 `eval` 與 `compare_retrievers.py` 立刻量出前後差距**。
> v0.2 已經在單案基準完成部分前期驗證（如 Voyage 與 `chunk-v3`），短期真正的高回報戰場在 2024 年度語料（5,143 片段、93 題、目前 retrieval 75/89）與生成收斂。

## 29.1 混合檢索（RRF）與 Reranker 移師年度語料實測

在單案 10 題上，關鍵字 baseline 已經頂到 7/7，導致 Voyage `voyage-4-large` 加權 RRF（7/7）與 `rerank-2.5`（7/7）看不出額外增益。但在 2024 年度語料（`hsq-2024`）裡，單場 73/84、跨場 2/5，還有 **14 題未命中**的真實改善空間。

短期具體做法：
1. **量測 Top-30 召回天花板**：先確認這 14 題漏網之魚有多少其實落在 baseline Top-9～Top-30。落在這裡的題目，單靠 reranker 就能直接救回來。
2. **在 `hsq-2024` 跑加權 RRF 與 `rerank-2.5`／`bge-reranker-v2-m3`**：擴大候選池到 30 筆、重排後再過 `diversify()`，驗證跨場題能否從 2/5 拉升。
3. **為 `hsinchu-council-2024` 補上領域詞表**：把新竹縣 13 鄉鎮市、主要局處與常見公共議題專有名詞寫進 `domains/hsinchu-council-2024/domain.json` 的 `entities.protected_terms`。

## 29.2 Metadata 過濾（場次、日期、機關）

目前查詢全靠字面打分，還沒有善用已存在資料庫裡的 `meeting_date`、`doc_type`、`speaker`：
- **時間軟加權**：偵測問題中的年份／月份（如「11/17」「2024 年」），對符合的 `meeting_date` 加權，同時不誤殺 `meeting_date IS NULL` 的議案。
- **文件型別偏好**：問題含「議決」「通過」「審查意見」時，提高 `bill`／`minutes` 權重。
- **多時間／多人名子查詢拆分**：遇到兩個年份或兩位發言者時，拆成子查詢各自取 Top-4 合併，直接補強年度跨場題。

## 29.3 題目集校準、擴充與干擾文件

v0.1 結案結論指出，4/7 的部分瓶頸來自評測題本本身與全有或全無判準：
1. **完成 2024 年度 93 題人工複核**：針對 `scripts/draft_questions.py` 草擬的題目逐批過 `scripts/audit_questions.py`，把跨場題從 5 題補到 15 題以上，避免跨場指標樣本過小。
2. **升版題目集規範（v0.2 評測）**：不動凍結的 v0.1 10 題，但在新題本中強制對齊「題幹字面問什麼」與 `expected_facts`，並將評分拆成「題幹直接正確率」與「要點召回率（細項分子／分母）」。
3. **刻意加入干擾文件（distractor stress test）**：確認單案加入大量同校其他議題（如校舍擴建、廢棄物）後，檢索與拒答（如 Q09）是否仍能維持穩定。

## 29.4 多供應商與新世代模型對照

- **Embedding 對照**：在 2024 年度 93 題（而非僅 10 題）上，橫向比較本機 `bge-m3`、Voyage `voyage-4-large`、OpenAI `text-embedding-3-small`/`large` 與 Qwen embedding，以 SQLite 取代 JSON 檔做快取。
- **生成模型天花板對照**：用完全相同的 `prompt-v4`（單輪 critic）在單案 10 題與年度抽樣上對照 **Qwen3（thinking mode）** 與雲端強模型，釐清剩餘漏細節究竟是 Qwen2.5 摘要慣性還是上下文設計上限；同時修正 `_merge_extra()` 重複 claim 與 critic 誤降 `partial` 的副作用。

## 本章重點

- 短期改進不追新架構，而是把已建好的工具（加權 RRF、rerank、Domain Pack 詞表、題本稽核）真正施展在 2024 年度大語料上。
- 修掉 `prompt-v5`/`v6` 的重複 claim、誤降 `partial` 與預設回復單輪 critic，就能立刻改善系統體感。
- 評測拆成「題幹正確率＋要點召回率」並完成不同模型家族對照，能為中期設計提供乾淨的定量依據。

## 練習

1. 列出目前 2024 年度語料 `eval/questions-2024.jsonl` 中 5 題跨場題的 `question_id`，跑一次 `--domain hsinchu-council-2024 eval --mode retrieval` 找出未命中的 3 題，判斷它們比較適合用「詞表」「軟過濾」還是「reranker」修。
2. 幫 `domains/hsinchu-council-2024/domain.json` 擬一份包含 15–20 個 `protected_terms` 的初步清單（新竹縣鄉鎮市、主要局處與常見設施名詞），並用 retrieval 評測驗證加入前後的分數變化。
