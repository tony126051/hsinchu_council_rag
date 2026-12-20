# 附錄 E 參考文獻與資料來源

> 彙整本專案使用的公開資料來源、授權條件、核心技術文獻，以及專案內部規格與報告索引。

## E.1 公開資料來源與授權

1. **歐噴資料庫（台灣地方議會資料集）**
   - 來源：`https://huggingface.co/datasets/openfun/tw-cc-data`（子集 `meet_transcript-hsq` 與新竹縣議案表）
   - 授權：CC BY 4.0（須保留「歐噴資料庫」署名與資料集來源）
   - 本專案凍結快照修訂版：`openfun/tw-cc-data@cc0cddb8e490fa37b2f7b41935ce67dc7ce378bd`
2. **新竹縣議會公開會議紀錄與質詢紀錄**
   - 來源：`https://www.hcc.gov.tw/record?lang=&program=195`
   - 授權：重用條件未明（決策 D3：repo 僅保留來源連結與取得方式，不重散布原檔）
3. **新竹縣政府議案公開查詢頁面**
   - 來源：`https://www.hsinchu.gov.tw/`（例：交通旅遊類乙8號、乙417號）
   - 備註：由上游資料集提供對應公開連結，後端於引用補齊時原樣附出。

## E.2 核心論文與技術參考

- **RAG 原始論文**：Lewis, P. et al. (2020). *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*. NeurIPS 2020.
- **BM25**：Robertson, S., & Zaragoza, H. (2009). *The Probabilistic Relevance Framework: BM25 and Beyond*. Foundations and Trends in Information Retrieval.
- **倒數排名融合（RRF）**：Cormack, G. V., Clarke, C. L., & Buettcher, S. (2009). *Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods*. SIGIR 2009.
- **HNSW 向量索引**：Malkov, Y. A., & Yashunin, D. A. (2018). *Efficient and Robust Approximate Nearest Neighbor Search Using Hierarchical Navigable Small World Graphs*. IEEE TPAMI.
- **ColBERT（Late Interaction）**：Khattab, O., & Zaharia, M. (2020). *ColBERT: Efficient and Effective Passage Search via Contextualized Late Interaction over BERT*. SIGIR 2020.
- **Matryoshka 表示學習**：Kusupati, A. et al. (2022). *Matryoshka Representation Learning*. NeurIPS 2022.
- **HyDE**：Gao, L. et al. (2022). *Precise Zero-Shot Dense Retrieval without Relevance Labels*. ACL 2023.
- **Lost in the Middle**：Liu, N. F. et al. (2023). *Lost in the Middle: How Language Models Use Long Contexts*. TACL 2024.
- **BGE-M3 多語多粒度向量**：Chen, J. et al. (2024). *BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation*.
- **GraphRAG**：Edge, D. et al. (2024). *From Local to Global: A Graph RAG Approach to Query-Focused Summarization*. Microsoft Research.
- **SQLite FTS5 文件**：`https://www.sqlite.org/fts5.html`

## E.3 本專案內部文件索引

| 文件 | 用途 |
|---|---|
| `hsinchu-council-rag-spec-v0.1.md` | 母規格：使用者故事、目標、評測門檻與多角色分工 |
| `hsinchu-council-rag-impl-spec-v0.1.md` | 實作規格：資料契約、SQLite schema、CLI、檢索與驗證規則（V1–V6）、v0.2 增補 |
| `ARCHITECTURE.md` | 系統架構、信任邊界與可替換接縫總覽 |
| `ROADMAP.md` | 里程碑狀態、評測總表、決策紀錄（D1–D8）與 v0.1 結案結論 |
| `domains/README.md` | Domain Pack 設定檔格式與新增場景指南 |
| `docs/rag-outline.md` | 本手冊原始章節大綱 |
| `eval/reports/`、`eval/reviews/` | 歷次自動化評測報告與逐題人工核對紀錄 |
