# 附錄 A 名詞表

> 依英文字母與常見中文術語整理，涵蓋本手冊與專案程式碼中最常出現的 RAG 專有名詞。

| 術語 | 英文／縮寫 | 說明 | 本專案對應 |
|---|---|---|---|
| **錨點（主題錨點）** | Anchor | 用來把省略前提的查詢（如純人名查詢）拉回本案範圍的核心專有名詞 | `data/case.json` 的 `schools`、`domain.json` 的 `anchors`、`scope_query()` |
| **近似最近鄰** | ANN (Approximate Nearest Neighbor) | 以些微精確度換取大規模向量檢索速度的索引演算法（如 HNSW、IVF） | 本專案片段數 ≤ 5,143，採暴力餘弦掃描，尚不需 ANN |
| **非對稱編碼** | Asymmetric Encoding | 對短查詢（`query`）與長文件（`document`）加不同前綴或參數再做 embedding | Voyage `input_type`、`scripts/compare_retrievers.py --input-type` |
| **BM25** | Best Matching 25 | 基於詞頻飽和（`k1`）與長度正規化（`b`）的經典詞彙檢索評分公式 | `ROADMAP.md` 比較對照組（CJK bigram，單案 4/7） |
| **片段** | Chunk | 可檢索、可引用的最小文本單位；過長才切分，短裁示不濾除 | `data/chunks.jsonl`、`chunk-v1` → `chunk-v3` |
| **乾淨環境驗證** | Clean-Room | 在全新暫存目錄、不帶舊 DB 與快取下，驗證從零重建與測試全過 | `scripts/clean_room.sh` |
| **上下文腐化** | Context Rot | 無關雜訊或過長上下文導致模型細節召回與拒答品質退化的現象 | Q05/Q06 長發言漏字、Q09 背景干擾 |
| **交叉編碼器** | Cross-Encoder | 把 `[query, document]` 一起送進模型計算跨字注意力的重排架構 | Voyage `rerank-2.5`、`bge-reranker-v2-m3` |
| **餘弦相似度** | Cosine Similarity | 衡量兩向量方向夾角餘弦值，與向量長度無關 | `scripts/compare_retrievers.py` 的 `cosine()` |
| **第二輪查證** | Critic / Refine Pass | 拿第一輪答案與原證據再問一次模型是否有遺漏要點 | `pipeline/answer/service.py` 的 `_refine()`（`prompt-v4`/`v5`） |
| **稠密檢索** | Dense Retrieval | 用連續低維向量（embedding）與空間距離做語意檢索 | `bge-m3`、Voyage `voyage-4` / `voyage-4-large` |
| **場景設定包** | Domain Pack | 把領域詞表、prompt、驗證政策、題本、manifest 與 DB 集中為設定檔 | `council_rag/domain.py`、`domains/<id>/domain.json` |
| **向量表示** | Embedding | 將文字映射到固定維度向量空間，使語意相近的文本距離接近 | 1024 維 `bge-m3` 與 `voyage-4` |
| **標準答案證據** | Gold Evidence | 評測題目預先人工標註的必備證據集合；跨場題須整組命中才算完整 | `eval/questions*.jsonl` 的 `gold_evidence_sets` |
| **落地／有憑有據** | Grounding | 確保模型的每個主張都有可回查的原始證據支持，不憑空捏造 | V1–V6 驗證器、後端 DB 補齊 `citations` |
| **混合檢索** | Hybrid Search | 結合詞彙檢索（精確詞）與稠密檢索（語意），常見融合法為 RRF | `scripts/compare_retrievers.py` 加權 RRF |
| **冪等性** | Idempotency | 相同輸入重複執行多次，產生的資料狀態與雜湊完全不變 | `ingest` 重跑不新增重複片段、`chunks.jsonl` SHA-256 不變 |
| **間接提示注入** | Indirect Prompt Injection | 藏在被檢索外部文件中的惡意指令，企圖挾持 LLM 行為 | `<evidence>` 定界、無外部工具、V1–V6 護欄 |
| **詞彙檢索** | Lexical Retrieval | 依字面詞彙重疊打分的檢索（如倒排索引、BM25、`instr()`） | `pipeline/retrieval/search.py`（單案 7/7） |
| **中間遺失效應** | Lost in the Middle | LLM 對長提示開頭與結尾注意力高、對中段資訊容易忽略的現象 | `t0059`（819 字）長發言細節漏抽 |
| **來源清單** | Manifest | 凍結所有匯入文件來源、日期、型別、雜湊與授權的單一真相清單 | `data/manifest.json`、`data/manifest-2024.json` |
| **分而治之抽取** | Map-Reduce | 先逐筆證據抽取事實（Map），再彙整回答（Reduce） | `ask --map-reduce`（`prompt-v6`） |
| **受保護詞** | Protected Terms | 不被切碎成 n-gram、直接給予高權重（100）的領域專有名詞與人名 | `pipeline/retrieval/terms.py` 的 `protected_terms()` |
| **重排** | Reranking | 在第一階段召回的候選池上，以高精準模型重新排序取 Top-k | `VoyageReranker`（`rerank-2.5`） |
| **倒數排名融合** | RRF (Reciprocal Rank Fusion) | 只依各路檢索名次（$\sum w_r / (k + \text{rank}_r)$）融合排名，無需校正分數尺度 | `scripts/compare_retrievers.py` 的 `rrf()` |
| **父子段檢索** | Small-to-Big / Parent-Child | 用細粒度子段做精準檢索，命中後回傳完整父段或鄰近段供生成 | 實作規格 §3.6 預留前後發言上下文擴充 |
