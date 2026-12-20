# 第 11 章 評測

> 對應大綱 11.1–11.5。沒有評測的 RAG 改進只是憑感覺調參。
> 評測要拆開量「檢索有沒有撈到」和「生成有沒有答對」，同時守住重現性與誠實原則——沒過門檻就誠實標未通過，不改題目美化分數。

## 11.1 題目集設計：單場、跨場、證據不足

一份合格的 RAG 題目集不能只放「問單一事實、答案就在第一段」的簡單題，必須刻意覆蓋系統最常出錯的三種題型：

1. **單場題（single-meeting）**：驗證基本精確檢索與細節覆蓋（金額、單位、路口、正式議決與理由）。
2. **跨場題（cross-meeting）**：答案散落在兩場以上會議（例如 2024 vs 2025，或 11/17 vs 11/18），測試 `diversify()` 跨場覆蓋與時間軸整合。
3. **證據不足題（insufficient）**：問語料裡確實沒有記載的事（自籌款、完工日期、得標廠商），專門測試拒答紀律與防幻覺。

本專案隨階段演進建立了三份題目集，各自扮演不同角色：

| 題目集 | 題數 | 組成 | 用途 |
|---|---|---|---|
| `eval/questions.jsonl` | 10 | 4 單場、3 跨場、3 證據不足 | v0.1 凍結基準（永不中途修改） |
| `eval/questions-v2.jsonl` | 21 | 原 10 題＋9 有答案＋2 證據不足 | 單案擴充驗證（chunk-v3 下 retrieval 16/16） |
| `eval/questions-2024.jsonl` | 93 | 84 單場、5 跨場、4 證據不足 | 2024 年度大語料評測（retrieval 75/89） |

每一行 JSONL 固定包含七個欄位：`question_id`、`case_id`、`question`、`expected_status`、`expected_facts`、`gold_evidence_sets`、`forbidden_claims`。其中刻意納入「提案與決議的差異」題（如 Q04）與明確的 `forbidden_claims`（如「已設置紅綠燈」「已完工」）。

## 11.2 指標：把管線拆開量

把檢索和生成混成單一總分，會完全看不出問題出在哪一環。本專案（`eval/runner.py`、`eval/metrics.py`）將指標分成五項，並定義各自的發布門檻：

| 指標 | 計算方式 | 程式自動／人工 | v0.1 門檻 |
|---|---|---|---|
| **檢索完整命中率** | 有答案題中，存在至少一組 `gold_evidence_sets` **全部**落在 Top-k 的題數／總題數 | 自動（`retrieval_hit()`） | ≥ 6/7 |
| **回答正確且引用支持** | `expected_facts` 全數出現在 claim 且每個引用都能支持內容的題數／總題數 | 人工核對（`eval/reviews/`） | ≥ 6/7 |
| **拒答率** | 證據不足題皆為 `status="insufficient"` 且 0 claims | 自動 | 3/3 |
| **無效引用** | claim 引用的 `chunk_id` 不在本次證據中的次數 | 自動 | 0 |
| **提案當決議／禁止主張** | `formal_decision` 無 `minutes`/`bill` 佐證，或命中 `forbidden_claims` 的次數 | 自動（`decision_without_minutes()`、`forbidden_hits()`） | 0 |

特別注意兩個設計巧思：
- **跨場題採「整組全中（all-in-set）」**：如果一題需要 2024 與 2025 兩段證據，只撈到其中一段算 **miss**，避免把只答一半當成檢索成功。
- **`--mode retrieval` 免模型**：即使沒有本機或雲端 LLM，也能在幾秒內跑完檢索評測，讓檢索迭代完全不卡在推論速度上。

## 11.3 Gold Evidence 的標註與維護

Gold evidence（標準答案證據）是整套評測的地基，也是最容易默默腐爛的地方。

本專案採用 **`chunk_id` 陣列的集合**（`gold_evidence_sets: [[id1, id2], ...]`），好處是支援「不同組片段都能回答同一題」的 OR 關係，組內則是 AND 關係。但代價在決策 D5 講得很白：**一旦切段規則改變，`chunk_id` 失效就必須重標**。

為了不讓題目集偷偷失真，v0.2 加入了獨立稽核工具 `scripts/audit_questions.py`，每次修改題本或重建 DB 後都自動檢查四件事：
1. **存在性**：所有 `gold_evidence_sets` 裡的 `chunk_id` 都真的存在於目前的 SQLite 索引中（抓出「舊 DB 配新題本」或切段改版忘記重標）。
2. **結構一致性**：證據不足題不能有 `gold_evidence_sets` 與 `expected_facts`，且建議至少一個 `forbidden_claims`；有答案題相反。
3. **題目去重與組成統計**：檢查重複題幹，自動依 `meeting_id` 計算單場／跨場數。
4. **事實與原文重疊度檢查**：用 `_common_span()` 比對每條 `expected_facts` 與 gold 原文的最長共同片段，小於 4 字元就印出提醒，協助抓出標錯段或過度腦補的期望要點。

擴充到 93 題年度評測集時，則用 `scripts/draft_questions.py` 從語料半自動產出草稿（附帶當下檢索排名），再由人工篩選與複核，避免純手動寫 90 題耗時過長。

## 11.4 報告可重現性

跑完評測如果只記「今天拿了 4/7」，三天後就沒人記得是用哪份語料、哪個切段版、哪個 prompt 跑出來的。

本專案每次執行 `python -m council_rag eval` 都會輸出成對的 `eval/reports/<timestamp>-<mode>.json` 與 `.md`，並在 `config` 區塊自動鎖死七個設定快照：

```json
"config": {
  "manifest_sha256": "78ac1557...",
  "chunker_version": "chunk-v2",
  "normalization_version": "norm-v1",
  "prompt_version": "prompt-v5",
  "model": { "name": "qwen2.5-32b-instruct-q4_k_m", "endpoint": "http://127.0.0.1:8080/v1" },
  "questions_sha256": "..."
}
```

`.md` 報告尾部會自動生成待填寫的「人工核對清單」，核對完成後另存於 `eval/reviews/<timestamp>-full.md` 並進版控。這樣半年後翻開任何一場實驗，都能精確對照是哪個 commit、哪組模型、哪個 prompt、錯在哪一題。

## 11.5 常見陷阱

做 RAG 評測有五個最常見、也最致命的陷阱：

1. **資料洩漏（leakage）**：把評測題目或 `expected_facts` 放進索引、同義詞表或提示詞範例裡。本專案規定題目集永不進索引、不進 prompt。
2. **用假模型當實績**：測試套件（81 passed）用假模型驗證流程與錯誤路徑，但規格明定「替身通過絕不算真模型通過」。
3. **指標混淆（把放寬解讀當正式通過）**：7B `prompt-v1` 若放寬只看「有回答且無錯誤引用」有 6/7，但按嚴格要點完整只有 1/7；這兩個數字意義完全不同，報告中必須分開寫清。
4. **小樣本過度解讀**：7 題裡差 1 題就是 14.3%。因此規格要求**一律回報分子／分母（如 4/7、75/89）**，不用 10 題宣稱「系統準確率 57%」。
5. **中途改題目或門檻美化成績**：本專案 v0.1 跑完九種設定最高停在 4/7，即使發現 Q03 題幹與 `expected_facts` 有粒度落差，仍堅持把 v0.1 標記為 **M3 未通過**，把題本調整留給升版後的 v0.2。

## 11.6 作法改進

1. **拆開「題幹直接正確率」與「要點召回率」**：目前人工核對採 all-or-nothing，漏一個次要詞整題就歸零；v0.2 應同時回報細項分子／分母（例如全部 `expected_facts` 命中幾項），訊號更細緻。
2. **對齊題幹與 `expected_facts`**：新建題本時明確規定——每個 `expected_facts` 都必須對應到題幹裡明確詢問的面向，避免像 Q03 問「哪個路口」卻考「後續無下文」。
3. **加入 LLM-as-a-Judge 輔助初篩（但保留人工終審）**：年度語料 93 題全數人工核對成本高，可用強模型對照 `expected_facts` 先做初評，人工專注抽核邊界與分歧題。
4. **納入延遲與 token 成本指標**：比較 `prompt-v4` 與 `v6`（map-reduce 多 8 次呼叫）時，把每題耗時與呼叫次數寫進報告摘要，避免為了微幅增益引入過高成本。

## 本章重點

- 評測題本必須涵蓋單場、跨場、證據不足三種題型，且至少包含領域關鍵邊界題（如提案 vs 決議）。
- 檢索與生成要拆開評分，並把自動指標（命中、拒答、無效引用、禁止主張）與人工核對（語意支持與完整度）分層處理。
- 每次評測報告都必須記錄資料、題本、切段、提示與模型的版本快照，並用 `audit_questions.py` 守住 gold evidence 品質。
- 一律回報分子／分母，不混比不同模型，不在同一版本裡偷改題目或門檻美化成績。

## 練習

1. 執行 `.venv/bin/python scripts/audit_questions.py --questions eval/questions.jsonl` 與 `--questions eval/questions-v2.jsonl`，觀察工具是否報出 `expected_facts` 與原文重疊度低的提醒，並檢查那幾條是否真的合理。
2. 比較 `eval/questions.jsonl`（10 題）與 `eval/questions-2024.jsonl`（93 題）的題型比例，討論在 93 題語料中跨場題只有 5 題會帶來什麼評估盲區。
3. 打開任一份 `eval/reports/*-full.json`，確認 `config` 裡有哪些欄位保證這份實驗可重現；還有什麼影響結果的參數（例如 `top_k`、`temperature`、`refine` 開關、context 長度）值得補進快照？

<details>
<summary>參考解答</summary>

1. **`audit_questions.py` 實測提醒與判讀**：
   - `eval/questions.jsonl` 報出 4 筆提醒：Q02（`請公所放到正確位置`）、Q03（`文林街與學府路口`）、Q05（`2024：文林街／學府路口號誌，提案後無下文`）、Q07（`11/17：要求公所處理正確車道線…`）；`questions-v2.jsonl` 共 10 筆提醒，最終兩者檢查結果皆為 `OK`。
   - **為什麼合理且不算錯**：這些 `expected_facts` 是人工把口語原文濃縮成精簡要點（例如原文說「文林街還學府路這一個路口」，要點寫成「文林街與學府路口」，連續共同字元只有「文林街」「學府路」各 3 字，剛好小於門檻 4）。這代表 `_common_span < 4` 是「值得人工瞄一眼是否標錯段」的訊號，不是硬錯誤。
2. **10 題 vs 93 題中跨場題比例的評估盲區**：
   - 單案 10 題中跨場佔 3/7 有答案題（43%）；2024 年度 93 題中跨場僅佔 **5/89 有答案題（5.6%）**。
   - **盲區**：① 年度總檢索率（75/89 = 84%）會被表現很好的單場題（73/84 = 87%）主導，掩蓋跨場題僅 2/5（40%）的嚴重弱點；② 樣本只有 5 題，多中 1 題就是 20%，統計雜訊太大，無法穩定區分不同跨場檢索策略的優劣。因此年度評測必須分開報單場／跨場，並擴充跨場題量。
3. **`eval/reports/*-full.json` 的 `config` 快照與可補欄位**：
   - 現有欄位：`manifest_sha256`、`chunker_version`、`normalization_version`、`prompt_version`、`model`（`name`、`endpoint`）、`questions_sha256`（外層另有 `top_k`、`mode`、`case_id`、`generated_at`）。
   - **值得補進快照的參數**：`refine` 開關（單輪／兩輪）、`map_reduce` 開關、`temperature`、模型端 `context_length`（如 8k vs 16k，本專案曾因 8k 爆窗而改 16k）、`domain_id` 以及 `git_commit` SHA。

</details>
