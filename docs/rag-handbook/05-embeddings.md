# 第 5 章 向量表示（Embedding）

> 對應大綱 5.1–5.6。Embedding 把文字變成向量，讓「意思相近」可以用距離計算。
> 它是稠密檢索（dense retrieval）的核心，但它不是萬靈丹：對專有名詞、數字、案號，
> 關鍵字往往更可靠。

## 5.1 直覺：語意 → 空間中的點

### 從文字到向量

Embedding 模型（embedding model）把一段文字映射成固定維度的向量：

```
"通學步道施工進度" → [0.0065, -0.0307, 0.0390, ..., -0.0121]   # 1024 維
"人行道改善工程進度" → [0.0061, -0.0289, 0.0412, ..., -0.0118]  # 相近
"國土署補助經費"     → [-0.0210, 0.0441, -0.0088, ..., 0.0302]  # 較遠
```

### 相似度（similarity）

- **餘弦相似度（cosine similarity）**：向量夾角的餘弦，只看方向、不看長度。
- **內積（dot product）**：向量已正規化時等於餘弦。
- **歐氏距離（Euclidean distance）**：向量已正規化時與餘弦單調對應。

本專案用餘弦：

```python
def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)
```

### 為什麼可以代表語意

模型在大量文字上學到「常出現在相似上下文」的詞有相近向量。
所以「通學步道」與「人行道」會靠近，「施工」與「工程」也會靠近。

### 限制

- **專有名詞與數字**：「乙417號」與「乙8號」語意很近，意思完全不同。
- **否定（negation）**：「有補助」與「沒補助」向量可能很接近。
- **長度**：長文 embedding 會被主題稀釋；短文則缺少上下文。
- **領域偏移（domain shift）**：一般語料訓練的模型，未必懂議事用語。

## 5.2 模型譜系

| 模型家族 | 取得方式 | 典型維度 | 中文／多語 | 備註 |
|---|---|---|---|---|
| bge-m3 | 開源，可本機 | 1024 | 多語，中文表現好 | 本專案在 M5 用 llama.cpp 實測 |
| Voyage（voyage-4 系列） | 雲端 API | 2048／1024／512／256 | 檢索導向 | 另有 `input_type`、量化輸出 |
| OpenAI text-embedding-3-small／large | 雲端 API | 1536／3072 | 多語可用 | 支援 `dimensions` 參數 |
| e5 系列 | 開源 | 384–1024 | 多語 | 常需 `query:`／`passage:` 前綴 |
| Qwen embedding | 開源 | 多種 | 中文導向 | 適合中文語料 |

選型不是看排行榜，而是看：語言、領域、維度、成本、是否可外送、可否重現。

本專案的比較結果（同一組 10 題、Top-8 完整證據命中）：

| 方法 | 命中 |
|---|---|
| 關鍵字 baseline（含錨點） | **7/7** |
| bge-m3 純 embedding | 5/7 |
| voyage-4 純 embedding | 5/7 |
| voyage-4＋`input_type` | 5/7 |
| BM25（CJK bigram） | 4/7 |

結論：在這個小而精確詞密集的語料上，純 embedding 還沒有贏過關鍵字。

## 5.3 維度、剪裁與量化

### 維度（dimension）

維度越高，能表達的細節越多，但儲存、計算與索引成本也越高。

- 一般 256–3072 維。
- 小語料（數百到數萬片段）差異不大；大語料才需要認真考慮。

### 剪裁（Matryoshka）

Matryoshka representation learning 讓同一組向量可以截斷成較低維度而仍保留大部分效果：
1024 維向量取前 512 維，品質只掉一點。好處是「一份模型、多種成本」。

### 量化（quantization）

| 型別 | 大小 | 用途 |
|---|---|---|
| float32 | 4 bytes／維 | 最高精度 |
| int8／uint8 | 1 byte／維 | 記憶體省 4 倍 |
| binary／ubinary | 1 bit／維 | 極省，適合初步篩選 |

Voyage 支援 `output_dtype`：`float`、`int8`、`uint8`、`binary`、`ubinary`；
`encoding_format` 可設 `base64` 減少傳輸量。
OpenAI 則用 `dimensions` 參數直接要低維向量。

本專案目前用預設 float、1024 維（Voyage 的預設），504 個片段用暴力比對就夠快，
還不需要量化或 ANN 索引（approximate nearest neighbor）。

## 5.4 多語與中文表現

- **分詞器（tokenizer）不同**：同一個中文字在不同模型可能是 1 個或多個 token，
  影響成本與上下文長度。
- **繁體與簡體**：多數模型看得懂，但訓練比例不同，繁體常是弱項。
- **英文榜單 ≠ 中文表現**：MTEB 等排行榜以英文任務為主，中文要自己測。
- **領域語言**：議事用語（質詢、議決、提案、附帶決議）與一般文章不同。

唯一可靠的方法：**用你自己的語料與題目測**。本專案的數字顯示，
在這個語料上 bge-m3 與 voyage-4 同為 5/7，都輸給關鍵字 7/7；
但 7 題樣本很小，差一題就是 14%，不宜過度解讀。

## 5.5 非對稱編碼（asymmetric encoding）

問題與文件的角色不同：「查詢」通常短、是問句；「文件」長、是陳述。
有些模型支援非對稱編碼，針對兩種角色加不同前綴或 prompt。

- Voyage：`input_type` 可設 `query` 或 `document`。
- e5：常見 `query:`／`passage:` 前綴。
- 效果：對檢索通常有幫助，但不保證。

本專案的比較腳本加 `--input-type` 後會分別送 `document`（片段）與 `query`（問題）。
實測 voyage-4 仍是 5/7，沒有提升。

**快取陷阱**：`input_type` 不同，產生的向量不同，快取 key 必須包含它，
否則會拿舊向量冒充新向量。本專案把 `input-type` 併進 `model_key` 就是為此。

## 5.6 快取：以文字雜湊為 key

Embedding 很貴（雲端要錢、本機要時間），所以一定要快取。

本專案的做法（`scripts/compare_retrievers.py`）：

```python
key = sha256(model_key + "\x00" + text)
```

- `model_key` 包含模型名、維度、`input_type`。
- `text` 是原始文字，不是正規化後的索引文字。
- 快取檔名由 `model_key` 產生 slug，例如 `var/embeddings-voyage-4-input-type.json`。
- 任何一項變更（換模型、換維度、換 `input_type`）都會自然失效，不會混用。

好處：重跑同一組設定不重複呼叫；換設定則重新計算，行為可預期。
壞處：快取檔是 JSON、越長越大；正式系統應改存 SQLite BLOB 或向量資料庫。

## 5.7 作法改進

1. **同一組題目、多模型對照**：bge-m3、voyage-4、voyage-4-large、OpenAI 3-small。
2. **混合檢索（hybrid）加權**：RRF 等權會把 baseline 命中擠出 top-k，應改加權或先擴大候選。
3. **重排（reranking）**：先用關鍵字召回，再用 cross-encoder／rerank 模型精排。
4. **題目集擴大**：7 題不足以區分 5/7 與 7/7。
5. **向量存進 SQLite**：減少檔案 I/O，便於與 metadata 一起查詢。
6. **ANN 索引**：片段數到數十萬時再考慮 HNSW 或 IVF。
7. **截斷策略**：依模型 token 上限截斷，而不是字元數。
8. **查詢擴展（query expansion）**：同義詞與子問拆解，改善短查詢。

## 本章重點

- Embedding 把語意變成可計算的距離；餘弦相似度是最常用的度量。
- 模型選型要看語言、領域、成本與可重現性，不是看英文排行榜。
- 維度、剪裁（Matryoshka）、量化（quantization）是成本與精度的取捨。
- 非對稱編碼（`input_type`）可能有用，但快取 key 必須包含它。
- 純 embedding 對精確詞不利；本專案中它尚未勝過關鍵字 baseline。
- 快取以「模型設定＋原文」雜湊為 key，換設定就換快取。

## 練習

1. 打開 `scripts/compare_retrievers.py`，說明為什麼 `model_key` 要包含 `input-type`。
2. 用 `--self-test` 跑一次，觀察雜湊向量（hash vector）的命中率，並解釋為什麼它不代表語意品質。
3. 找一個「乙8號」與「乙417號」的片段，想想 embedding 為何難以區分兩者。

<details>
<summary>參考解答</summary>

1. **為什麼 `model_key` 必須包含 `input-type`**：
   - 開啟 `--input-type` 時，Voyage 等非對稱模型會在編碼端對 `document` 與 `query` 套用不同內部前綴／提示，同一段文字產出的向量與不帶 `input_type` 時完全不同。
   - `scripts/compare_retrievers.py` 的快取 key 是 `sha256(model_key + "\x00" + text)`，把 `:input-type` 併進 `model_key`（並反映在快取檔名 `var/embeddings-<slug>.json`），才能確保兩種模式不會互讀對方的舊向量造成評測汙染。
2. **`--self-test` 實測結果與原因**：
   - 實測單案 10 題結果：`baseline 7/7`、`embedding 3/7`（僅 Q01–Q03 命中，漏 Q04–Q07）、`hybrid 4/7`。
   - `SelfTestEmbedder` 只是把字元 1-gram 與 2-gram 用 MD5 雜湊投射到 256 維向量，它只能算字面字元重合（且存在雜湊碰撞），完全不懂同義語意（如「施工爭議」↔「實體人行道被弄掉」），用途僅限於在無金鑰／CI 環境驗證腳本流程。
3. **Embedding 為何難區分「乙8號」與「乙417號」**：
   - 兩份議案都屬於新竹縣新豐鄉松林國小周邊交通號誌／行穿線改善，上下文詞彙高度相似（路口、號誌、設置、交通旅遊類），在語意空間裡兩者向量非常接近；高維稠密向量對單純的編號數字差異（`8` vs `417`）不敏感，這正是需要保留關鍵字保護詞精確匹配的原因。

</details>
