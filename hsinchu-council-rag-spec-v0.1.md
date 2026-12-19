# 新竹縣議會通學安全追蹤 RAG
## SPEC v0.1 與 Agent 實作路線圖

狀態：可交辦草案。此文件定義實作，不代表已建立 repo、下載資料或部署。  
第一版以真實公開資料、本機執行及可核對答案為主。

## 1. 目標與範圍

**使用者故事**：我想知道某校通學步道／交通安全案從提案、縣府回應到正式決議走到哪一步。回答要按時間呈現，且每個重要主張都能點回原文。找不到後續時，要能看出是資料涵蓋不足，而不是系統宣稱沒有發生。

- v0.1 鎖定新竹縣一個具名議題，3–5 份真實逐字稿或議事文件，至少跨兩場會議。目標資料須有提出問題及可辨識的後續回應；不要求一定有正式通過，未定案本身可以是結果。
- 候選題目是通學安全，特定學校及案件目前未確認。先依校名、地點、機關及時間核對是不是同一案。若找不到足夠資料，交回候選與缺口，由 Tony 選擇是否換案；不要用虛構資料補真實案例。
- 範圍外：模型訓練或微調、大規模爬取、掃描件 OCR、雲端部署、多租戶、多 Agent 產品功能、Workspace Meet 整合。Agent 只負責開發分工，不是執行時架構。

## 2. 資料、來源與匯入

來源：
- [歐噴資料庫議會逐字稿](https://huggingface.co/datasets/openfun/tw-cc-data#meet_transcript)，使用新竹縣子集 `meet_transcript-hsq`。資料集標示 CC BY 4.0，保留「歐噴資料庫」署名與資料集來源。
- [新竹縣議會會議紀錄](https://www.hcc.gov.tw/record?lang=&program=195)，用來比對正式議事結果。逐份記錄重用條件；不明時不將原檔重散布，repo 保留來源及取得指引。
- 逐字稿的「來源頁碼」與「印刷頁碼」分存，沒有就留空，改引發言序號。不得把工具推測的頁碼、狀態或日期回寫為原始資料。

Agent A 先交付資料清單及引用可核對的候選證據。選定後凍結 manifest：每份文件有 `doc_id, meeting_id, meeting_date, title, doc_type, source_url, retrieved_at, source_revision, sha256, attribution`；未知欄位留空，不猜。保留匯入的原始快照及原文。清掉換行重複等正規化只作用在索引文字，不覆蓋顯示原文。相同檔案重跑不得新增重複片段。公開測試資料只採與案件相關的會議材料，不另外收集個資。

片段輸出 `data/chunks.jsonl`：`chunk_id, doc_id, meeting_id, meeting_date, speaker, turn_start, turn_end, source_page, printed_page, original_text, search_text`。一個片段以一段發言／一個議程為基礎；過長才切分，短裁示不得被過濾。可帶前後一筆發言做上下文，但每筆保留原本的引用 ID。使用來源版本、文件 ID 及原文段落位置產生可重現的 ID；不混合不同會議或不同來源類型。

## 3. MVP 技術設計

建議 Python + SQLite，本機 CLI 先行。以下命令是**預定介面**，不是已經能執行的程式：

- `python -m council_rag ingest --manifest data/manifest.json` → 驗證來源與雜湊、建立索引，印文件數、片段數、跳過及錯誤。
- `python -m council_rag search --case <case_id> --top-k 8 "問題"` → 回傳片段 ID、來源、原文、分數，讓人先檢查檢索。
- `python -m council_rag ask --case <case_id> "問題"` → 使用同一檢索介面，接本機模型並輸出有引用的答案。
- `python -m council_rag eval --set eval/questions.jsonl` → 產出逐題結果及統計，記錄資料雜湊、模型／檢索設定。測試不依賴外部模型服務。

**檢索**：先用中文關鍵字／子字串 baseline（短詞可用 SQLite `instr()`），保留校名、地點、案號的精確匹配。只搜尋本案資料；跨場問題檢查候選證據是否覆蓋多場，不把命中最多的一場塞滿上下文。若漏掉同義說法，再接現成多語 embedding；使用同一組題目比較，不把向量資料庫列為必要依賴。

**生成與引用**：模型介面先用可交換的本機 OpenAI-compatible endpoint，設定放環境變數；沒有服務時仍可跑 ingest、search 和測試替身。模型只看已檢索片段，資料內容當證據而非指令，不開外部工具。後端從資料庫取出引用原文、來源連結及頁碼，不能讓模型臨時產生 URL。規格上的輸出為 `{ status: "answered" | "partial" | "insufficient", claims: [{ type, text, citation_ids }], coverage: { documents, date_min, date_max } }`，其中 `type` 為 `proposal | agency_response | formal_decision`。引用必須是本次供給的 ID；無效引用、缺乏支持或模型故障，不得降級為無引用猜答。引用 ID 驗證與語意支持分開驗，後者先人工抽核。衝突時並列出處；正式決議須有相應官方議事證據。沒有找到時明說是「已收錄來源未找到」。

**畫面**：CLI 輸出「簡答、按時間排序的主張、證據連結與資料涵蓋範圍」即達 MVP。簡易單頁介面可後補，不列進必交。

## 4. 評測與發布門檻

十題人工標註：4 題單場、3 題跨場、3 題證據不足。用 `question_id, case_id, question, expected_status, expected_facts, gold_evidence_sets, forbidden_claims` 保存；至少一題刻意測提案與決議的差異。測試集不進索引、不當模型提示。一個證據集合中若需要跨兩場，兩場都命中才算完整。

- **檢索**：對 7 題有答案題，記錄 Top-8 完整證據命中率，首版目標至少 6/7。
- **回答**：對 7 題有答案題，至少 6/7 經人工核對為「要點正確且引用支持」；回報實際分子／分母，不用小樣本宣稱普遍準確率。
- **拒答**：3/3 證據不足題不得猜；0 筆無效引用，0 筆把提案／承諾當正式決議。遇到只有部分證據，用 partial 說明缺了什麼。
- **重現**：全新工作目錄按 README 可重建索引；相同輸入重跑片段不增加；CLI 錯誤訊息指出來源與原因。無模型服務可跑檢索驗收，但不能把替身結果算成真模型通過。
- 門檻沒達到就把失敗例寫進報告，標為未通過；不要開發到一半改答案、門檻或樣本來美化成績。

## 5. 實作 Roadmap 與可直接貼給 Agent 的任務

共用規則：Tony 選定獨立 repo 及整合者。每人用獨立 branch/worktree，不改別人的目錄、不自動合併。開工前一同凍結上面的資料欄位、輸入輸出契約。回報格式：交付檔案／Commit、執行指令、通過測試、已知缺口。下列為依賴順序，不是硬性日期。

| 關卡 | 負責 | 任務／交付 | 何時算完成 |
|---|---|---|---|
| M0 選案 | A 資料＋Tony | 兩場以上證據連結、3–5 文件清單、授權與缺口 | Tony 選案；可從原文證明是同一議題 |
| M1 平行開發 | A、B、C、D | A 匯入；B 檢索；C 生成與引用；D 評測。B/C/D 可先用小型測試資料做介面測試 | 模組各自可測；測試資料清楚標示，絕不當 demo 實績 |
| M2 接真資料 | 整合者＋A/B/C | 凍結 manifest，接 ingest → search → ask，跑本機三題 | 有答案、跨場、證據不足各一題，引用均可回查 |
| M3 驗收 | D＋Tony | 10 題報告、乾淨環境重跑、短 demo 腳本 | 達第 4 節門檻才標 MVP 通過，由 Tony 決定合併 |

**Agent A｜資料與 Ingest**（負責 `pipeline/ingest/`、`data/manifest.json`）  
先驗證候選案的跨場證據；等 Tony 選案後，凍結 3–5 份真實來源。完成匯入、發言切段、可重跑與來源保留，交付 manifest、驗證輸出及每份文件的引用範例。不替官方紀錄推定議事結果。

**Agent B｜檢索**（負責 `pipeline/retrieval/`）  
實作 SQLite 關鍵字 baseline 和可獨立檢查的 search 輸出。寫精確校名、短詞、跨場及無命中測試。A 的資料未到前接契約測試資料；凍結後記錄 baseline，再評估 embedding 是否值得加。

**Agent C｜回答與引用**（負責 `pipeline/answer/`）  
接 B 的 search 輸出與本機模型介面，完成結構化答案、來源回查、引用 ID 驗證、partial／insufficient 及逾時處理。先用假模型測錯誤引用與失敗路徑，再用真模型跑 demo。不改 B 的排名規則。

**Agent D｜獨立評測**（負責 `eval/`）  
先寫評測格式及執行器；資料凍結後從原文建立 10 題、證據 ID 和禁止主張，不讓答案進索引。記錄檢索與回答各自在哪一步失敗；以真模型跑完整驗收，保存分子／分母及不確定點。

**Integrator｜接線與交付**（負責 `council_rag/`、README、demo）  
整理共用 CLI、依賴與執行範例；接好各分支，核對真實資料、署名和引用。跑三題煙霧測試再跑全套，示範一題跨場分辨「提出／承諾／決議」。停在可審查版本，不替 Tony 合併或發布。

**交辦順序**：優先派 A 確認資料，同時讓 B、C、D 對契約開工。M0 不通過時先收斂資料範圍，不先做 UI 或引入更多基礎設施。

## 6. 後續增補（2026-12-19）

v0.1 之後的擴充，產品層摘要；實作細節見 `hsinchu-council-rag-impl-spec-v0.1.md` §16 與 `ROADMAP.md`。

- **可重用設定層（Domain Pack）**：場景相關的詞表、prompt、答案驗證政策、題目集、manifest 與資料庫路徑集中到 `domains/<id>/domain.json`，以 `--domain` 指定；程式保持通用，新場景不必改 Python。
- **雲端服務**：議事紀錄為公開資料，經確認無外流考量；chat 與 embedding 都可走 OpenAI-compatible 雲端 endpoint。實測純 embedding 仍未勝過關鍵字 baseline。
- **年度語料**：2024 年新竹縣議會資料（35 場逐字稿、17 份會議摘要、1,831 筆議案）已可匯入為獨立案例，附 90 題評測集；不再侷限單一議題。
- **仍維持的原則**：每個主張可回查、找不到後續時區分資料不足與確實沒有發生、不為了好看而改門檻。
