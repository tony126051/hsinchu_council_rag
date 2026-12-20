# 第 7 章 檢索

> 對應大綱 7.1–7.6。檢索是整個 RAG 的上限——沒撈進 Top-k 的證據，後面的模型再強也答不出來。
> 本章從詞彙檢索、稠密檢索一路講到混合融合、查詢理解與跨場覆蓋，並對照本專案如何把檢索從 6/7 推到 7/7。

## 7.1 詞彙檢索：TF-IDF、BM25 與中文無分詞

詞彙檢索（lexical retrieval）用「查詢詞與文件的字面重疊」打分。

### TF-IDF 與 BM25

- **TF（term frequency）**：詞在該片段出現越多次越相關，但應有邊際遞減（出現 50 次不會比 5 次重要 10 倍）。
- **IDF（inverse document frequency）**：越稀有的詞越有鑑別力（如「文林街」「乙8號」遠比「新竹縣」「處理」有資訊量）。
- **BM25**：在 TF-IDF 上加入詞頻飽和（`k1`，常用 1.2）與文件長度正規化（`b`，常用 0.75），避免長文天然佔便宜。

### 中文沒有空白分詞怎麼辦

英文可以按空白切詞，中文不行。常見三條路：
1. **分詞器（jieba、CKIP）**：語意較自然，但容易切碎專有名詞或案號，且多一層外部依賴。
2. **字元 n-gram（bigram / trigram）**：零詞典依賴、不漏專有名詞，但會產生很多無意義切片。
3. **保護詞＋滑動 n-gram（本專案做法）**：先把已知專有名詞整塊抽出來給高權重，剩下的中文段落才切 2–4 字滑動 n-gram。

本專案 `pipeline/retrieval/terms.py`（`terms-v1`）的實作規則：
- **受保護詞（權重 100）**：從 `case.json`／Domain Pack 與 DB 發言者表（`db.case_speakers()`）取出校名、錨點、地點、案號、人名、人工同義詞，最長優先抽離，避免被切碎。
- **其餘 CJK 片段**：長度 2–4 取整段；長度 >4 切 2–4 字滑動 n-gram，權重等於詞長（2 / 3 / 4），濾掉全由停用字（`STOP_CHARS`）組成的詞。
- **拉丁／數字**：整段保留，權重 `min(len, 8)`。
- **評分與決定性排序**（`pipeline/retrieval/search.py`）：`score = Σ (min(tf, 5) × weight)`，完整查詢（長度 ≥4）出現加 10 分；平手依 `(meeting_date, chunk_id)` 升冪排序，確保每次結果完全可重現。

實測對照非常有趣：在單案 10 題上，純 CJK bigram BM25 只拿到 **4/7**（漏 Q05、Q06、Q07），而保護詞加權 baseline 拿到 **7/7**——因為在專業領域裡，「校名、人名、案號不被切碎且權重拉高」比一般統計公式更關鍵。

## 7.2 稠密檢索：向量近鄰

稠密檢索（dense retrieval）把問題與每個片段都轉成 embedding 向量，用餘弦相似度排序。

- **強項**：能跨過字面差異。例如問題問「施工爭議」，原文寫「把保護行人的實體人行道弄掉、占用車道」，詞彙完全不同，但語意接近。
- **弱項**：容易混淆相似的專有名詞（案號、人名、路口名），且對短查詢或中文領域術語不穩定。

本專案實測（同一組單案 10 題、Top-8）：
- `bge-m3`（本機 M5 Metal）：**5/7**（漏 Q05、Q06）
- `voyage-4`（雲端）：**5/7**（漏 Q05、Q06）
- `voyage-4-large`（雲端）：**6/7**（漏 Q06）

三個強 embedding 模型在這個語料上都沒有贏過保護詞關鍵字 baseline（7/7），說明稠密檢索應該是「互補」，不是無腦取代關鍵字。

## 7.3 混合檢索：RRF 與加權融合

既然詞彙檢索擅長精確詞、稠密檢索擅長語意，自然會想把兩者的排名合在一起。

最常見的無尺度融合演算法是 **RRF（Reciprocal Rank Fusion）**，不看原始分數大小（因為關鍵字分數可能是 320，餘弦是 0.78，不能直接相加），只看各自的名次：

$$\text{RRF}(d) = \sum_{r} \frac{w_r}{k + \text{rank}_r(d)}$$

本專案 `scripts/compare_retrievers.py` 的實作（預設 `k = 60`）：

```python
def rrf(rankings: list[list[str]], k: int = 60, weights: list[float] | None = None) -> list[str]:
    weights = weights or [1.0] * len(rankings)
    scores: dict[str, float] = {}
    for ranking, weight in zip(rankings, weights):
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + weight / (k + rank)
    return sorted(scores, key=lambda item: (-scores[item], item))
```

**實測踩到的坑**：
- 當 `voyage-4`（5/7）與關鍵字 baseline（7/7）做**等權 RRF（1:1）**時，混合結果反而掉回 **5/7**——因為較弱的排名把原本排在 Top-8 邊緣的正確片段擠出去了。
- 改用 `voyage-4-large` 搭配 `--rrf-weight-baseline` 加權後（chunk-v3 下權重 1–5 皆測），結果回到 **7/7**（與 baseline 持平）。

這點很值得記住：**混合檢索不是自動變好**；如果其中一路檢索明顯較弱，等權融合反而會拉低整體命中率，必須靠加權或擴大融合池再用 reranker 收斂。

## 7.4 查詢理解：人名、錨點、同義詞與改寫

很多檢索失敗不是評分公式不好，而是**使用者的問法省略了前提**。

最典型的真實案例是本專案的 **Q06**：
> 「2025 年 11 月施工爭議中，吳傳地與何智達各質疑什麼？」

這題沒有寫校名「松林國小」，而且何智達的原文（`t0039`）完全沒出現「施工爭議」四個字。這導致兩個階段的修復：
1. **發言者入索引＋人名詞表（`chunk-v2`）**：把 `speaker` 納入 `search_text`，並自動從 DB 撈出本案發言者當受保護詞，讓吳傳地與何智達的發言先能被撈到。
2. **主題錨點擴充（`scope_query`）**：只撈人名會把同一位議員在別的議題（例如其他學校或預算）的發言全部拉進 Top-8。`pipeline/retrieval/search.py` 的做法是——當查詢出現發言者姓名、卻沒有任何案件錨點詞（如「松林國小」）時，自動把案件錨點補進查詢：

```python
def scope_query(query: str, case: dict, names: list[str]) -> str:
    q = normalize(query)
    anchor_terms = [a for a in (case.get("anchors") or case.get("schools") or []) if a]
    anchors = [a for a in anchor_terms if normalize(a) in q]
    if anchors or not any(normalize(n) in q for n in names):
        return query
    joined = " ".join(anchor_terms)
    return f"{query} {joined}" if joined else query
```

就這十行規則，單案檢索命中率從 **6/7 → 7/7**。同時，**同義詞**（如「通學步道」↔「人行道」）維持人工維護於 `case.json`／Domain Pack 並進版控，不做黑箱自動擴充，確保行為可預期。

相對地，當語料擴張到 **2024 年度全縣語料（`hsq-2024`，5,143 片段）** 時，因為不再只有單一學校當錨點，沒有錨點詞表的情況下 retrieval 為 **75/89**（單場 73/84、跨場 2/5），這正好說明單案錨點無法直接複製到開放式大語料，需要更通用的查詢理解（如 LLM query rewriting 或子問拆解）。

## 7.5 多樣性與跨場覆蓋

在跨時間追蹤的場景（「2024 與 2025 議員分別反映了什麼？」「11/17 與 11/18 工務處各說了什麼？」），單純取分數最高的 Top-8 有一個致命問題：**命中詞最多的那一場會議會把 8 個名額全佔滿**，另一場的證據根本進不了上下文。

本專案 `pipeline/retrieval/diversify.py` 用了一個簡單但極有效的規則：
- 只要候選來自 **2 場以上會議**，每場最多佔 `ceil(top_k / 2)` 個名額（Top-8 時每場上限 4 筆）。
- 先在上限內依分數挑滿；如果總數還不夠 `top_k`，才放寬上限補齊。
- 若候選本來就只有單場，不做限制。

這個機制只用了不到 40 行程式碼，卻是跨場題能同時撈齊兩場證據的關鍵。

## 7.6 Metadata 過濾

當使用者已經在問題裡點名條件時，與其靠詞頻硬湊，不如直接用結構化欄位縮小候選池：

- **範圍過濾（已實作）**：所有查詢一律先以 `documents.case_id = ?` 隔離案件。
- **時間過濾（如「2024 年」「11 月 18 日」）**：可用 `meeting_date` 範圍篩選，減少其他年份同校討論的干擾。
- **文件型別過濾（`doc_type`）**：問「正式議決」時優先鎖定 `bill`／`minutes`；問「質詢內容」時鎖定 `transcript`。
- **發言者過濾（`speaker`）**：點名特定議員或處長時，可直接加權或過濾 `speaker` 欄位。

實務上要注意**軟過濾（boost）與硬過濾（WHERE）的差異**：例如 2024 年度語料的上游議案表缺少 `meeting_date`（為 `null`），若對年份做硬過濾，會把無日期的議案整批濾掉。

## 7.7 作法改進

1. **年度語料的跨場檢索（目前 2/5）**：多場議題常在不同場次用不同詞彙描述，需結合子問拆解（依時間／主題分別檢索再合併）與語意檢索加權融合。
2. **補上 IDF 與欄位權重**：在保護詞機制上引入 IDF，並區分「標題命中」「發言者命中」「正文命中」的權重，避免高頻詞在 5,000+ 片段語料中稀釋稀有關鍵詞。
3. **時間與型別軟過濾**：解析查詢中的年份／日期與「議決／提案」意圖，對符合的 `meeting_date`、`doc_type` 加分，但不誤殺缺欄位的舊資料。
4. **相鄰發言擴充（`t-1` / `t+1`）**：質詢與答覆常分布在連續兩段發言；命中議員段時可連帶檢視下一段官員回應（各自保留原本 `chunk_id`）。

## 本章重點

- 中文詞彙檢索在專業語料上，**受保護詞（不切碎＋高權重）＋滑動 n-gram** 實測勝過純 bigram BM25（7/7 vs 4/7）。
- 純 embedding 不必然贏過關鍵字；等權 RRF 甚至可能被較弱的一路拖累，必須用同一題本實測與調權重。
- 查詢理解（發言者入索引＋`scope_query` 錨點）能低成本補回使用者省略的前提，把單案檢索推到 7/7。
- `diversify()` 用每場上限 `ceil(top_k / 2)` 防止單一場次塞滿上下文，是跨場題的基本護欄。
- Metadata 過濾要注意上游缺值（如無日期議案），多數情況下軟加權比硬過濾安全。

## 練習

1. 用 `python -m council_rag search --case hsq-songlin "2025 年 11 月施工爭議中，吳傳地與何智達各質疑什麼？"` 觀察輸出中的「查詢詞」，找出哪些詞權重是 100、哪個詞是 `scope_query` 補上的。
2. 讀 `pipeline/retrieval/diversify.py`，舉一個例子說明：當 `top_k=8` 且兩場會議候選分別有 10 筆與 2 筆時，最後實際會怎麼分配名額。
3. 查看 `eval/questions-2024.jsonl` 裡 5 題跨場題中未命中的 3 題，分析它們漏召回的原因是「詞彙落差」「跨場配額」還是「缺少錨點」。
