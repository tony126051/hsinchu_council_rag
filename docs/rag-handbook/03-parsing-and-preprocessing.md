# 第 3 章 解析與前處理

> 對應大綱 3.1–3.4。這一章處理「文字進到系統之前」的事：解析（parsing）、
> 正規化（normalization）、斷詞與切分（tokenization），以及版本化。
> 原則很簡單：**原始文字唯讀，索引文字是衍生物。**

## 3.1 格式與解析器（parsing）

### 常見格式

| 類型 | 格式 | 解析工具 | 備註 |
|---|---|---|---|
| 結構化 | JSON、JSONL、CSV、TSV | 標準庫 `json`、`csv` | 一列一筆，欄位固定 |
| 欄式資料 | Parquet（Apache Parquet） | `pyarrow`（開發依賴） | 上游常以 Parquet 釋出 |
| 半結構化 | HTML、XML、Markdown | 標準庫或解析器 | 版面與樣式混在內容裡 |
| 文件 | PDF（Portable Document Format） | 文字層抽取；掃描檔需 OCR | 版面、頁碼、表格是難點 |
| 純文字 | TXT | 讀檔 | 編碼（encoding）問題最常見 |

### 本專案的來源

- **逐字稿**：JSONL，一行一筆發言紀錄。欄位是中文鍵名：
  `順序`、`姓名`、`發言內容`、`來源頁碼`、`印刷頁碼`。
- **議案**：JSON，欄位為 `案由`、`說明`、`審查意見`、`議決`、`備註`。
- **上游快照**：Hugging Face 上的 Parquet，由 `scripts/export_case_snapshot.py`
  在有 `pyarrow` 的環境重建；平常執行期不需要它。

`pipeline/ingest/adapters.py` 是這一層的接縫（adapter）：

```python
@dataclass(frozen=True)
class Turn:
    order: int
    speaker: str | None
    text: str
    source_page: str | None
    printed_page: str | None
```

轉接器（adapter）的責任只有一件事：把外部格式轉成內部統一的 `Turn` 或文字，
不負責切段、不負責索引。

### 解析的失敗模式

- **編碼（encoding）**：UTF-8 含 BOM、Big5、CRLF 換行。
- **欄位缺漏**：`姓名` 為空、`發言內容` 缺失。
- **巢狀結構**：欄位裡又包 JSON。
- **HTML entity**：來源文字裡有未解碼的 `&nbsp;`、`&amp;`（本專案的議案文字就出現過 `&nbsp;`）。
- **表格與版面**：PDF 的文字層順序不等於閱讀順序，需要版面分析（layout analysis）。

## 3.2 文字正規化（normalization）

同一段話有很多種寫法，索引與比對前要先統一，否則「看起來一樣」的字串其實不相等。

### Unicode 與基本處理

- **Unicode 正規化（normalization）**：`NFC`、`NFD`、`NFKC`。`NFKC` 會把全形（full-width）
  轉半形（half-width）、相容字元轉標準字元，適合檢索。
- **大小寫**：轉小寫（lowercase），讓 `Voyage` 與 `voyage` 可比。
- **空白**：收斂連續空白（whitespace collapsing）。
- **標點與控制字元**：標點（punctuation）與控制字元（control characters）轉成空白，避免黏住詞。

本專案的 `normalize()`（`council_rag/text.py`，版本 `norm-v1`）：

```
NFKC → lowercase → 標點與控制字元轉空白 → 收斂空白
```

關鍵原則：**只供索引與比對使用，不得覆蓋顯示原文。**
資料庫因此同時存 `original_text`（給模型與讀者）與 `search_text`（給檢索）。

### 中文與英文的不同處理

- **英文**：可用斷詞（tokenization）、詞幹（stemming）、詞形還原（lemmatization）、
  停用詞（stopwords）。
- **中文**：沒有空白可斷，常見做法是斷詞（word segmentation，如 jieba）
  或字元 n-gram（character n-gram）。
- 本專案選擇 **n-gram**：2、3、4 字元滑窗，加上停用字元（stop characters）；
  人名、校名、案號等則列為保護詞（protected terms），優先且整段匹配。
  這樣不需要額外依賴，也避免斷詞錯把專有名詞拆開。

### 正規化的陷阱

- 過度正規化會把不同意思的字合在一起（例如把標點全刪）。
- 正規化版本改了，索引就必須重跑：`NORMALIZATION_VERSION` 要進 `meta` 表與評測報告。
- 顯示與索引要分離：讀者看到的必須是原文，不是 `search_text`。

## 3.3 切段前的準備（chunking prep）

切段（chunking）是第 4 章的主題，但前處理要先決定「切在哪裡」。

本專案（`pipeline/ingest/chunker.py`，`CHUNKER_VERSION = "chunk-v2"`）：

- **優先切在發言輪次邊界**：一個 `Turn` 一或多個 chunk，不跨發言者合併。
- **過長才切**：`MAX_CHARS = 1200`，以句子邊界 `。！？；\n` 找切點；
  找不到夠好的切點就硬切（hard cut）。
- **索引文字加發言者**：`index_text(text, speaker)`，因為人名只存在 `speaker` 欄位。
- **Chunk ID 可追蹤**：`{doc_id}:t{turn:04d}-{turn:04d}`，長段落加 `:s1`、`:s2`。

這裡的取捨：不重疊（no overlap），因為引用需要精確段落；
句子邊界優先，因為半句話的片段對生成有害。

## 3.4 前處理的契約與版本

前處理是契約，不只是函式：

| 版本 | 常數 | 影響 |
|---|---|---|
| 正規化 | `NORMALIZATION_VERSION = "norm-v1"` | `search_text` 的內容 |
| 切段 | `CHUNKER_VERSION = "chunk-v2"` | chunk 邊界與 chunk ID |
| Manifest | `manifest_sha256` | 來源內容 |
| Schema | `SCHEMA_VERSION` | SQLite 結構 |

這些值都要寫進資料庫 `meta` 表與評測報告（`eval/reports/*.json` 的 `config`）。
理由見第 2 章：manifest 沒變不代表索引沒變；版本不一致時，比較出來的數字沒有意義。

對應測試：`tests/test_text.py`（正規化）、`tests/test_chunker.py`（切段與 ID）。

## 3.5 作法改進

1. **HTML 實體（entity）解碼**：用 `html.unescape()` 清掉 `&nbsp;`、`&amp;`。
2. **零寬字元（zero-width）與控制字元**：明確移除 `U+200B`、`U+FEFF` 等，不只轉空白。
3. **標題納入索引文字**：案號常只在文件標題，`index_text` 應併入 title。
4. **句子切分獨立化**：目前切段用標點找邊界；若要做第二輪查證（refine）、摘要，值得有獨立的句子切分器（sentence splitter）。
5. **OCR 管線**：掃描 PDF 需要 OCR（例如 Tesseract）與版面分析（layout analysis），並保留頁碼對應。
6. **混合語言**：中英夾雜時，英文詞用空白切、中文用 n-gram，規則要寫清楚。
7. **個資（PII）處理**：人名、電話、地址的遮罩或最小化，依授權與用途決定。
8. **去重**：同一段模板文字重複出現在多份文件時，應在索引層去重或降權。

## 本章重點

- Parsing、normalization、tokenization 決定模型「能看到什麼」，錯誤會一路放大。
- 原文與索引文字必須分離；正規化只服務檢索與比對。
- 中文用 n-gram 或斷詞是取捨；protected terms 保護專有名詞。
- 前處理要有版本（`norm-v1`、`chunk-v2`），並寫進報告。
- 轉接器（adapter）只做格式轉換，不偷做切段或索引。

## 練習

1. 打開 `council_rag/text.py`，用一段含全形標點、英文大寫、連續空白的文字，手動追蹤 `normalize()` 的輸出。
2. 找一個含 `&nbsp;` 的議案片段，說明未解碼會如何影響檢索。
3. 比較 `original_text` 與 `search_text`（`search --json`），列出至少三個差異。

<details>
<summary>參考解答</summary>

1. **`council_rag/text.py` 的 `normalize()` 手動追蹤**：
   - 輸入範例：`"　松林國小（Ａ２類）　　設置「號誌」！！"`
   - ① `unicodedata.normalize("NFKC", text).lower()` → `" 松林國小(a2類)  設置「號誌」!!"`（全形空白、英數、括號、驚嘆號轉半形，英文轉小寫）。
   - ② 將 Unicode 類別開頭為 `P`（標點）或 `C`（控制字元）的字元全換成空白 → `" 松林國小 a2類   設置 號誌  "`。
   - ③ `_WS.sub(" ", ...).strip()` 收斂連續空白並去頭尾 → `"松林國小 a2類 設置 號誌"`。
2. **未解碼 HTML 實體（如 `&nbsp;`）對檢索的影響**：
   - 若直接保留 `&nbsp;`，經 `normalize()` 後標點 `&` 和 `;` 轉空白，會留下殘餘英文字 `nbsp` 夾在原本相鄰的中文字之間（例如 `松林 nbsp 國小`），導致精確子字串 `instr(search_text, '松林國小')` 完全失配。
3. **`original_text` 與 `search_text` 的至少三個差異**：
   - 標點與大小寫：`original_text` 保留全形標點、換行與英文大寫（如 `A2`）；`search_text` 全轉半形小寫且標點全轉單一空白。
   - 附帶 metadata：`chunk-v3` 下 `search_text` 尾部額外併入了正規化後的 `speaker`（發言者）與 `doc.title`（文件標題），`original_text` 絕不包含這些補充文字。
   - 用途分離：`original_text` 供模型閱讀與最終引用回查展示；`search_text` 僅供 SQLite `instr()` 與評分比對。

</details>
