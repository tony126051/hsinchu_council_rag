# RAG 手冊大綱：原理、實作、評測與改進

這份大綱以「任何 RAG 場景都能套用」為目標，並用本專案的議會案例當貫穿範例。
每一章都按同一個節奏：**技術原理 → 作法 → 作法改進**，最後回到未來工作。

貫穿範例：新竹縣議會第 20 屆第 6 次定期會質詢紀錄，松林國小通學安全
（5 份文件、數百個片段、2024-05 至 2025-11）。它可以替換成任何語料：
法院判決、客服紀錄、醫療指引、內部 Wiki。

---

## 前言

- 這本書怎麼讀：原理 → 作法 → 已知弱點 → 下一步
- RAG 不是一個模型，是一條管線；每個環節都可以單獨評測與替換
- 為什麼用議會資料示範：多發言者、跨場次、提案／回應／決議混雜、日期與案號重要、每個主張都要能回查

# 第一部 基礎原理

## 第 1 章 RAG 是什麼

- 1.1 LLM 的三個缺口：知識截止、幻覺、無法查證
- 1.2 定義：檢索 + 條件生成
- 1.3 譜系：關鍵字 → 稠密向量 → 混合 → agentic
- 1.4 管線解剖：ingest → index → retrieve → rerank → prompt → generate → validate → evaluate
- 1.5 何時該用 RAG、何時該用微調、何時兩者並用
- 例：`ask()` 的五步「檢索→提示→模型→驗證→補引用」

## 第 2 章 資料與語料

- 2.1 文件類型：結構化（議案表）、半結構化（議事錄）、非結構化（逐字稿）
- 2.2 Metadata 的價值：場次、日期、機關、發言者、案號、頁碼
- 2.3 來源追蹤與授權：授權標示、manifest 雜湊、不重散布原檔
- 2.4 語料快照與可重建性
- 例：`data/manifest.json`（sha256）、`scripts/export_case_snapshot.py`、`var/` 不進版控

## 第 3 章 解析與前處理

- 3.1 格式：PDF、HTML、parquet、JSONL、純文字
- 3.2 領域特殊性：發言者標記、印刷頁 vs 來源頁、案號縮寫
- 3.3 正規化：全形半形、異體字、空白、日期格式
- 3.4 清理與去重：冪等匯入
- 例：`normalize()`、相同 manifest 重跑不新增片段

## 第 4 章 切段（Chunking）

- 4.1 為什麼要切：上下文長度、檢索粒度、引用粒度
- 4.2 策略：固定長度 / 結構切 / 語意切 / 父子段（small-to-big）
- 4.3 大小與重疊的權衡
- 4.4 Chunk ID 與版本化：gold evidence 是 ID，切段一改就要重標
- 4.5 切段版本與資料庫的一致性（舊索引配新 gold = 假 miss）
- 例：`chunk-v2`、`doc:t0009-0009` 格式

## 第 5 章 向量表示（Embedding）

- 5.1 直覺：語意 → 空間中的點；餘弦相似度
- 5.2 模型譜系：bge-m3、Voyage、OpenAI text-embedding-3、e5、Qwen embedding
- 5.3 維度、剪裁（Matryoshka）、量化（int8/binary）
- 5.4 多語與中文表現：英文強項不等於中文強項
- 5.5 query / document 非對稱編碼
- 5.6 快取：以文字雜湊為 key，換模型就換快取
- 例：關鍵字 baseline 7/7、bge-m3 5/7、Voyage-4 5/7、BM25 4/7

## 第 6 章 索引與儲存

- 6.1 倒排索引 vs 向量索引（HNSW、IVF、Flat）
- 6.2 向量資料庫的取捨：FAISS、Chroma、Milvus、pgvector、SQLite
- 6.3 「最小可行」原則：小語料用硬碟掃描就夠
- 6.4 Schema 設計：documents / chunks / metadata / 版本
- 例：SQLite 單檔、`instr()` 子字串搜尋、明確不把向量 DB 列為必要依賴

## 第 7 章 檢索

- 7.1 詞彙檢索：TF-IDF、BM25、CJK bigram（中文無分詞）
- 7.2 稠密檢索：向量近鄰
- 7.3 混合檢索：RRF、加權融合
- 7.4 查詢理解：人名、錨點、同義詞、query rewriting
- 7.5 多樣性與跨場覆蓋：不要讓命中最多的一場塞滿上下文
- 7.6 Metadata 過濾（時間、機關、文件型別）
- 例：詞權重評分、發言者姓名入索引、`scope_query` 錨點、`diversify()`

## 第 8 章 重排（Reranking）

- 8.1 為什麼要重排：召回寬、精準窄
- 8.2 Cross-encoder、ColBERT、LLM rerank
- 8.3 雲端 rerank 服務
- 8.4 重排的評測方式
- 例：本專案尚未實作，是下一步

## 第 9 章 提示工程與生成

- 9.1 上下文組裝：證據排序、標籤、截斷
- 9.2 輸出契約：JSON schema、欄位語意
- 9.3 決定性：temperature 0、固定 prompt 版本
- 9.4 進階策略：map-reduce、refine、critic、子問分解、self-consistency
- 9.5 模型差異：小模型、大模型、雲端模型
- 9.6 Prompt 版本管理與 A/B
- 例：`prompt-v1` 到 `v6` 的演進與分數

## 第 10 章 驗證與 Grounding

- 10.1 Schema 驗證與型別檢查
- 10.2 引用驗證：每個主張必須對到檢索到的 chunk
- 10.3 拒答：證據不足時說不知道
- 10.4 主張分類：提案／要求 vs 機關回應 vs 正式決議
- 10.5 驗證失敗的降級策略：重試、去格式重送、保留原答案
- 例：V1–V6 validator、無效引用 0、禁止主張 0

## 第 11 章 評測

- 11.1 題目集設計：單場、跨場、證據不足
- 11.2 指標：檢索命中（Top-k 完整證據）、回答正確、拒答、引用有效率、人工核對
- 11.3 gold evidence 的標註與維護
- 11.4 報告可重現性：模型名稱、endpoint、prompt 版本、時間戳
- 11.5 常見陷阱：資料洩漏、指標混淆、不同模型分數不可混比
- 例：題目集、retrieval 模式免模型、`eval/reports/*.json`

## 第 12 章 錯誤分析

- 12.1 錯誤分類：切段、檢索、生成、驗證、題目本身
- 12.2 案例解剖：議員姓名提問一開始檢索不到
- 12.3 從錯誤到修正的迴圈：重標、改索引、改 prompt
- 12.4 回歸測試：每次修正都留一題
- 例：Q03、Q05、Q06 的細節缺漏與拒答

# 第二部 進階主題

## 第 13 章 進階檢索

- 13.1 Query expansion / HyDE / multi-query
- 13.2 Self-query：自然語言 → metadata 過濾
- 13.3 遞迴檢索與 step-back prompting
- 13.4 時間感知檢索（「2024 到 2025 發生了什麼」）

## 第 14 章 進階索引

- 14.1 GraphRAG：實體關係圖（人–案–場次–機關）
- 14.2 多向量與摘要索引
- 14.3 階層式索引與父子段
- 14.4 Metadata 強化與 faceted search

## 第 15 章 上下文工程

- 15.1 Lost in the middle、context rot
- 15.2 證據壓縮與去重
- 15.3 引用為先的生成（先引後答）

## 第 16 章 Agentic RAG

- 16.1 工具使用：search、fetch、計算、比對
- 16.2 規劃–檢索–驗證迴圈
- 16.3 多步驟查證與 critic 的角色
- 16.4 何時不該 agentic：成本、延遲、不可控性

## 第 17 章 多模態 RAG

- 17.1 掃描 PDF、表格、圖面
- 17.2 OCR 與版面分析
- 17.3 影像證據的引用方式

## 第 18 章 安全與濫用

- 18.1 檢索文件中的 prompt injection
- 18.2 資料汙染與來源信任
- 18.3 輸出護欄：禁止主張、引用檢查

## 第 19 章 隱私、授權與合規

- 19.1 公開資料與非公開資料的界線
- 19.2 個資與人名處理
- 19.3 雲端外送的判準
- 19.4 授權標示與再利用

## 第 20 章 成本、延遲與部署

- 20.1 雲端 vs 本機：品質、速度、費用、可重現性
- 20.2 快取策略：embedding 快取、答案快取
- 20.3 Rate limit 與退避重試（免費層 3 RPM／10K TPM 的實例）
- 20.4 批次 API 與離峰作業
- 20.5 打包：CLI、API 服務、容器

## 第 21 章 可觀測性與維運

- 21.1 日誌與追蹤：每次檢索、每個模型呼叫
- 21.2 版本管理：資料、切段、prompt、模型
- 21.3 回歸測試與 golden set
- 21.4 A/B 與線上評測

# 第三部 工程化與可重用

## 第 22 章 Domain Pack：把場景變成設定

- 22.1 什麼該進設定、什麼該留在程式碼
- 22.2 `domain.json` 的組成：詞表、prompt、驗證政策、題目集、來源
- 22.3 與程式碼的接縫：loader、prompt pack、answer policy
- 22.4 新場景的五步流程：資料 → 詞表 → prompt → 題目集 → 執行
- 例：`council_rag/domain.py`、`domains/hsinchu-council/`

## 第 23 章 專案結構與接縫

- 23.1 分層：`council_rag/`（CLI、DB、契約）、`pipeline/`（業務）、`eval/`（評測）
- 23.2 來源轉接器：新格式要寫程式，不是設定
- 23.3 契約優先：型別與驗證
- 23.4 零執行期依賴的取捨
- 例：`pipeline/ingest/adapters.py`、`council_rag/contracts.py`

## 第 24 章 測試策略

- 24.1 單元測試 vs 契約測試
- 24.2 假模型與 fixed fixtures：不燒錢也能測完整流程
- 24.3 Self-test embedder：驗證管線，不代表語意品質
- 24.4 Clean-room：沒有開發環境也能重現
- 例：`tests/`、`scripts/clean_room.sh`、`--self-test`

## 第 25 章 雲端 vs 本機部署

- 25.1 什麼可以雲端：chat、embedding、rerank
- 25.2 什麼通常留在本機：資料庫、切段、評測指標
- 25.3 金鑰管理：環境變數、不要進版控
- 25.4 供應商混搭：chat 一家、embedding 一家
- 例：`COUNCIL_RAG_*` 與 `VOYAGE_API_KEY`

# 第四部 本專案案例

## 第 26 章 新竹縣議會案例地圖

- 26.1 資料規模與組成
- 26.2 目錄結構與責任分層
- 26.3 資料流：manifest → SQLite → 檢索 → 回答 → 報告

## 第 27 章 決策紀錄

- D1 案件選擇
- D2 本機模型評測環境
- D3 授權未明時的處理
- D4 embedding 是否加入（baseline 門檻邏輯）
- D5 gold evidence 用 chunk ID

## 第 28 章 一題的完整旅程

- 問題 → 詞彙抽取 → SQLite 檢索 → 錨點／多樣化 → prompt → 模型 → 驗證 → refine → 輸出引用

# 第五部 改進與未來工作

## 第 29 章 短期

- 混合檢索（RRF）與 reranker 實測
- Metadata 過濾（場次、日期、機關）
- 題目集擴充與干擾文件
- 多供應商 embedding 對照（bge-m3、Voyage、OpenAI）

## 第 30 章 中期

- 多案件與跨案比較
- 時間軸輸出（提案 → 回應 → 決議）
- 發言者／人名詞表維護流程
- 評分自動化與人工核對介面

## 第 31 章 長期

- 知識圖譜（GraphRAG）
- Agentic 查證（自動比對說法與後續決議）
- 微調或蒸餾小模型做 critic
- 公開 API／網站

## 附錄

- A 名詞表（embedding、BM25、RRF、chunk、gold evidence…）
- B 題目集全文
- C Prompt 版本紀錄
- D 模型與分數對照表
- E 參考文獻與資料來源
