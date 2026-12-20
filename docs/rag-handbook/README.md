# RAG 手冊：原理、實作、評測與改進

這套手冊以「任何 RAG 場景都能套用」為目標，並以本專案的新竹縣議會通學安全追蹤（單案 5 份文件／504 片段，以及 2024 年度 1,883 份文件／5,143 片段）作為貫穿範例。每章皆按 **技術原理 → 本專案作法與實測 → 作法改進 → 本章重點 → 練習** 的節奏編排。

大綱總覽：[docs/rag-outline.md](../rag-outline.md)

---

## 第一部 基礎原理

1. [第 1 章 RAG 是什麼](01-what-is-rag.md)
2. [第 2 章 資料與語料](02-data-and-corpus.md)
3. [第 3 章 解析與前處理](03-parsing-and-preprocessing.md)
4. [第 4 章 切段（Chunking）](04-chunking.md)
5. [第 5 章 向量表示（Embedding）](05-embeddings.md)
6. [第 6 章 索引與儲存](06-indexing-and-storage.md)
7. [第 7 章 檢索](07-retrieval.md)
8. [第 8 章 重排（Reranking）](08-reranking.md)
9. [第 9 章 提示工程與生成](09-prompting-and-generation.md)
10. [第 10 章 驗證與 Grounding](10-validation-and-grounding.md)
11. [第 11 章 評測](11-evaluation.md)
12. [第 12 章 錯誤分析](12-error-analysis.md)

## 第二部 進階主題

13. [第 13 章 進階檢索](13-advanced-retrieval.md)
14. [第 14 章 進階索引](14-advanced-indexing.md)
15. [第 15 章 上下文工程](15-context-engineering.md)
16. [第 16 章 Agentic RAG](16-agentic-rag.md)
17. [第 17 章 多模態 RAG](17-multimodal-rag.md)
18. [第 18 章 安全與濫用](18-security-and-abuse.md)
19. [第 19 章 隱私、授權與合規](19-privacy-licensing-compliance.md)
20. [第 20 章 成本、延遲與部署](20-cost-latency-deployment.md)
21. [第 21 章 可觀測性與維運](21-observability-and-ops.md)

## 第三部 工程化與可重用

22. [第 22 章 Domain Pack：把場景變成設定](22-domain-pack.md)
23. [第 23 章 專案結構與接縫](23-project-structure-and-seams.md)
24. [第 24 章 測試策略](24-testing-strategy.md)
25. [第 25 章 雲端 vs 本機部署](25-cloud-vs-local-deployment.md)

## 第四部 本專案案例

26. [第 26 章 新竹縣議會案例地圖](26-case-study-map.md)
27. [第 27 章 決策紀錄](27-decision-log.md)
28. [第 28 章 一題的完整旅程](28-journey-of-a-question.md)

## 第五部 改進與未來工作

29. [第 29 章 短期改進](29-short-term-improvements.md)
30. [第 30 章 中期演進](30-mid-term-improvements.md)
31. [第 31 章 長期願景](31-long-term-vision.md)

## 附錄

- [附錄 A 名詞表](appendix-a-glossary.md)
- [附錄 B 題目集全文](appendix-b-question-sets.md)
- [附錄 C Prompt 版本紀錄](appendix-c-prompt-history.md)
- [附錄 D 模型與分數對照表](appendix-d-model-benchmarks.md)
- [附錄 E 參考文獻與資料來源](appendix-e-references.md)
