# 第 8 章 重排（Reranking）

> 對應大綱 8.1–8.4。初檢索的任務是「別漏掉（高召回）」，重排的任務是「把真正回答問題的幾段推到最前面（高精準）」。
> 兩階段架構（retrieve → rerank）是現代 RAG 的標準骨架，但是否值得引入，仍要看它在自己題本上的實測增益。

## 8.1 為什麼要重排：召回寬、精準窄

把所有事情都交給第一階段檢索，會碰到一對結構性矛盾：

- **第一階段（bi-encoder 或關鍵字索引）必須快**：它要掃描幾千到幾百萬個片段，所以**問題與文件各自獨立編碼或獨立建索引**，無法讓查詢裡的每個字與文件裡的每個字細緻交互比對。
- **送進 LLM 的上下文必須精簡**：你不可能把 Top-50 全塞進 8k–16k context，這不只花錢、拖慢推論，還會引發 lost-in-the-middle 與摘要漏細節。

**兩階段檢索（two-stage retrieval）**把這兩個需求拆開：

```
全語料（504 ～ 5,143+ 片段）
   │  第一階段：快速召回（關鍵字 / 向量 / 混合），取 Top-20 ~ Top-50
   ▼
候選池（20 ~ 50 筆）
   │  第二階段：重排模型精讀 (query, document) 成對關係，取 Top-8
   ▼
精選證據（8 筆） → 送進生成模型
```

只要正確答案有進 Top-20，重排就能把它拉進 Top-8；反過來說，**如果第一階段根本沒撈進 Top-20，重排再強也無中生有**。

## 8.2 Cross-encoder、ColBERT 與 LLM Rerank

重排模型主要有三條技術路線，在精準度與延遲之間做不同取捨：

| 路線 | 運作方式 | 精準度 | 延遲／成本 | 常見代表 |
|---|---|---|---|---|
| **Cross-encoder** | 把 `[query, document]` 拼成同一段輸入 Transformer，直接輸出相關度分數 | 高（完整跨字注意力） | 中（每筆候選跑一次前向傳播） | `bge-reranker-v2-m3`、Voyage `rerank-2.5`、Cohere Rerank |
| **Late Interaction（ColBERT）** | 保留每個 token 的向量，查詢時算 MaxSim 細粒度匹配 | 中高 | 低～中（可預先存文件 token 向量，但佔空間） | ColBERTv2、Jina-ColBERT |
| **LLM Rerank** | 直接用生成式 LLM 逐筆打分（pointwise）或整批排序（listwise） | 很彈性，懂複雜條件 | 高（吃 token 且較慢，可能不決定性） | 7B–70B Instruct 或雲端 LLM |

在多數文字 RAG 系統裡，**專用 Cross-encoder 是性價比最高的起點**：它比 bi-encoder 看得更細（能辨識「問完工日 vs 只提進度」、「乙8號 vs 乙417號」的細微差異），又比呼叫大模型排序快一個數量級。

## 8.3 雲端 Rerank 服務與本專案實作

如果本機沒有 GPU 跑 cross-encoder，雲端 rerank API 是很輕量的選項——因為每次查詢只送 20–50 個候選片段，不像全量 embedding 要掃整份語料，費用與限速壓力都小得多。

本專案在 `scripts/compare_retrievers.py` 實作了 `VoyageReranker`，串接 Voyage AI 的 `/v1/rerank` 端點（模型 `rerank-2.5`）：

```python
class VoyageReranker(Reranker):
    def rerank(self, query: str, documents: list[str], top_k: int | None = None) -> list[int]:
        payload: dict = {"model": self.model, "query": query, "documents": documents}
        if top_k:
            payload["top_k"] = top_k
        body = _post_json(
            f"{self.base_url}/rerank", payload, self.api_key, self.timeout, "rerank"
        )
        data = sorted(body["data"], key=lambda item: -item["relevance_score"])
        return [item["index"] for item in data]
```

流程如下：
1. 先用關鍵字 baseline 拉寬候選池（`--rerank-candidates 20`）。
2. 把這 20 筆原文連同查詢送到 `rerank-2.5`，取得依 `relevance_score` 排序的新索引。
3. 截斷成 Top-8，再計算完整證據命中率。

**一個實作時容易忽略的細節**：重排之後**要不要再套 `diversify()`（跨場上限）**？
Cross-encoder 是逐篇打分（pointwise），它不知道第 1 名到第 5 名剛好都來自同一場會議。如果直接取 rerank 的前 8 名而不做跨場保護，跨場題仍有可能被單一場次擠滿。

## 8.4 重排的評測方式

評測重排千萬不能只看「最後分數有沒有變」，而要同時看**三個數字**：

1. **召回池命中率（Recall@N，例如 Top-20）**：先確認 gold evidence 有沒有進入候選池，否則你測不出 reranker 實力。
2. **重排前後的 Top-k 命中率（Recall@8）**：有沒有把原本排第 9–20 名的 gold 救進前 8，且沒有把原本在前 8 的 gold 踢出去。
3. **排名品質（MRR / NDCG）與延遲成本**：就算 Top-8 命中率相同，把 gold 從第 7 名推到第 1 名對後端生成仍有幫助（減少 lost-in-the-middle）；但要衡量這點增益值不值得多付一次 API 延遲與外部依賴。

**本專案實測結果（單案 10 題、Top-8，候選池 20）**：

| 方法 | Top-8 完整證據命中 | 備註 |
|---|---|---|
| 關鍵字 baseline（含錨點） | **7/7** | 零外部依賴、本地毫秒級 |
| 關鍵字 Top-20 → Voyage `rerank-2.5` | **7/7** | 無退化、但也無額外增益 |

因為單案 baseline 已經頂到 7/7 天花板，所以本專案**沒有把 reranker 接進主流程 `pipeline/retrieval/`**，只留在比較腳本裡。真正會看出 reranker 價值的戰場，是 2024 年度語料（5,143 片段、目前 baseline 75/89，單場 73/84、跨場 2/5）——那裡還有 14 題未命中，且候選雜訊比單案高一個數量級。

## 8.5 作法改進

1. **在 2024 年度語料（93 題）上測重排**：把 baseline Top-30～50（或關鍵字＋embedding 聯集）送進 `rerank-2.5` 或本機 `bge-reranker-v2-m3`，量測能否把 75/89 往上推。
2. **重排與 `diversify()` 結合**：先對候選池做 cross-encoder 打分，再用重排分數走一次跨場上限配額，兼顧精準度與跨場覆蓋。
3. **加入 rerank 快取與門檻過濾**：以 `(rerank_model, query, chunk_id)` 快取分數方便反覆評測；同時觀察 `relevance_score` 分布，看低分門檻能否協助提前擋掉證據不足題（如 Q09）的無關片段。
4. **記錄 MRR／首位排名**：評測腳本不只報 Top-8 二元命中，一併紀錄 gold 片段的平均倒數排名，確認重排是否改善了上下文順序。

## 本章重點

- 重排解決「第一階段要快、生成上下文要精」的矛盾：召回放寬到 Top-20～50，重排再收斂回 Top-k。
- Cross-encoder 讓查詢與文件完整交互注意力，是精準度與成本最均衡的選擇；但 pointwise 打分不保證跨場多樣性。
- 評測重排必須分開看「候選池召回（Recall@20）」與「重排後命中（Recall@8）」，不能只看最終總分。
- 本專案已在 `scripts/compare_retrievers.py` 實測 Voyage `rerank-2.5`（單案 7/7，與 baseline 持平），尚未併入主檢索管線；真正檢驗其價值應放在年度大語料。

## 練習

1. 閱讀 `scripts/compare_retrievers.py` 中 `VoyageReranker` 與 RRF 的呼叫段落，確認 rerank 後是否有再經過 `diversify()`；如果沒有，在跨場題上可能會發生什麼事？
2. 在 2024 年度語料（`var/council-2024.db`、`eval/questions-2024.jsonl`）上，先統計 baseline 在 Top-8 vs Top-30 的完整證據命中率差了幾題，估算加入 reranker 的理論上限。
3. 思考如何用 `rerank` 的 `relevance_score` 協助改善拒答題（如 Q08–Q10）：設定一個分數下限有什麼好處，又有什麼誤殺風險？

<details>
<summary>參考解答</summary>

1. **`scripts/compare_retrievers.py` 的 rerank 後是否有再呼叫 `diversify()`**：
   - **沒有**。第 362–367 行直接取 `r_ids = [candidates.hits[i].chunk_id for i in order][: args.top_k]`（同樣地，第 348–350 行的 `rrf()` 後也沒有再過 `diversify()`）。
   - **跨場風險**：cross-encoder 是逐篇獨立打分（pointwise），若 20 筆候選中有 8 筆都集中在某場發言極密集的會議且語意分數偏高，rerank 直接截前 8 名可能會把另一場的唯一 gold 片段踢出 Top-8。解法是把 rerank 回傳的 20 筆分數重新組回 `(score, row, ())` 後再過一次 `diversify(..., top_k)`。
2. **2024 年度語料估算 reranker 理論上限的做法**：
   - 先建好年度 DB（`python -m council_rag --domain hsinchu-council-2024 ingest`），分別以 `--top-k 8` 與 `--top-k 30` 跑 `eval --mode retrieval`：
     - 設 Top-8 命中為 $H_8$（目前 75/89），Top-30 命中為 $H_{30}$。
     - 差值 $\Delta = H_{30} - H_8$ 就是「已進候選池但排在第 9–30 名」的題數，也就是**對 baseline Top-30 做重排能救回來的理論上限**；沒進 Top-30 的題目必須先改善第一階段召回，加 reranker 無效。
3. **用 `relevance_score` 下限輔助拒答的利弊**：
   - **好處**：若所有候選片段的 cross-encoder 相關度都低於門檻（例如 `< 0.25`），可在送 LLM 前直接短路回 `insufficient`，大幅降低 14B/32B 對無關背景硬答的機率，也省下推論成本。
   - **誤殺風險**：不同語意題型的分數分布差異很大（短問句、口語轉述或跨場綜合題的分數天生偏低），硬設固定門檻容易誤把有答案題（如 Q06 口語段 `t0039`）整題拒答；實務上須先在驗證集上繪製「有答案 vs 證據不足」最高分分布，或只做低置信警示而非硬截斷。

</details>
