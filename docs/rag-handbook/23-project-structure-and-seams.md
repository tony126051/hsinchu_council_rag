# 第 23 章 專案結構與接縫

> 對應大綱 23.1–23.4。RAG 很容易寫成一支 1,500 行的義大利麵腳本——前處理、SQL、prompt、HTTP 呼叫和評測全攪在一起，改一處壞三處。
> 本章解剖本專案的三層目錄、可替換接縫、契約優先設計，以及「零執行期第三方依賴」背後的工程取捨。

## 23.1 三層分層與單向依賴

本專案在實作規格第 2 節開工前就鎖死模組邊界，分成三個互不越權的層：

```
council_rag/       應用與共用層：CLI（只做參數解析與結束碼）、DB、契約驗證、Domain Pack、共用 dataclass
pipeline/          業務管線層：
  ├── ingest/        manifest 驗證、格式轉接、切段、正規化
  ├── retrieval/     詞彙抽取、評分排序、跨場覆蓋
  └── answer/        模型 client、prompt、V1–V6 驗證、輸出渲染
eval/              獨立評測層：題目集載入、執行器、指標、報告、人工核對紀錄
```

這套結構有兩條硬規矩：
1. **`pipeline/*` 之間互不 import**（只有 `answer/service.py` 呼叫 `retrieval/search.py` 的公開介面）：`ingest` 不知道檢索怎麼打分，`retrieval` 不知道回答怎麼組 prompt，`answer` 不改檢索排名。共用型別（`Document`、`Chunk`、`SearchHit`）一律放 `council_rag/models.py`。
2. **`council_rag/cli.py` 不寫業務邏輯**：只負責解析 CLI 參數、組裝依賴、印出 `--json` 或人可讀輸出，以及把內部例外轉成固定結束碼（`0` 成功、`2` 用法錯、`3` 資料／契約錯、`4` 模型服務錯、`5` 輸出違反契約）。

正因為這條邊界在 M0 就凍結，M1 階段四個 Agent（A/B/C/D）才能在不同 branch 平行開發，最後由 Integrator 接線一次跑通。

## 23.2 來源轉接器：新格式要寫程式，不是設定

第 22 章說把場景變成設定，但**有一件事不該塞進設定檔：解析全新的檔案格式**。

不同資料源的欄位命名、巢狀結構、頁碼規則與髒資料五花八門，硬用 JSON 規則去寫解析器只會變成難讀又難測的迷你程式語言。本專案把格式轉接集中在 `pipeline/ingest/adapters.py`，目標只有一個——把異質來源統一轉成內部型別 `Turn`（或乾淨原文）：

```python
@dataclass(frozen=True)
class Turn:
    order: int
    speaker: str | None
    text: str
    source_page: str | None
    printed_page: str | None
```

目前 `adapters.py` 支援三種議會格式：
- `transcript_turns()`：把逐字稿 JSONL 的 `順序 / 姓名 / 發言內容 / 來源頁碼 / 印刷頁碼` 轉成排序後的 `Turn` 序列。
- `bill_text()`：把議案 JSON 依固定欄位順序（`案由 / 說明 / 審查意見 / 議決 / 備註`）拼成保留原貌的文字，不加摘要、不改寫。
- `note_text()`：把會議摘要 JSON 渲染成保留日期與摘要原文的文字（標記 `doc_type="other"`，不當正式議事紀錄）。

一旦通過轉接器進入 `Turn`，後面的切段（`chunker.py`）、正規化（`normalize.py`）、SQLite 儲存、檢索、回答與評測全部共用同一套程式碼。未來接法院判決 HTML、Markdown Wiki 或 PDF 表格，只需新增一個轉接函式。

## 23.3 契約優先：型別與驗證

多人（或多 Agent）協作 RAG 時，最容易在整合階段爆開的是「上游改了欄位名、下游還在讀舊欄位」。

本專案採用**契約優先（contract-first）**：先在 `council_rag/contracts.py` 定義三道不可妥協的邊界契約，再寫業務程式碼：

1. **`validate_manifest()`**：檢查 `manifest_version == 1`、11 個必備文件欄位（`DOC_REQUIRED`）、`doc_id` 合法 ASCII 與不重複、`doc_type` 白名單、64 碼小寫 hex `sha256`、`YYYY-MM-DD` 日期格式。
2. **`validate_chunk_record()`**：檢查 `chunks.jsonl` 每行不多不少恰好 11 個欄位（`CHUNK_FIELDS`），且 `original_text` 不得為空。
3. **`validate_answer()`**：檢查模型輸出符合 `{status, claims, missing}` 結構與允許的 `claim_types`。

任何一邊違反契約，立刻拋出 `ContractError` 或 `AnswerValidationError`（fail fast），不會讓髒資料流進資料庫或悄悄產出無引用的假答案。

## 23.4 零執行期依賴的取捨

看一眼 `pyproject.toml` 與專案實作，會發現一個很反直覺的選擇：**整個 `council_rag` 執行期只依賴 Python 3.12 標準庫**（`sqlite3`、`urllib.request`、`json`、`hashlib`、`argparse`、`dataclasses`），連 `requests`、`pydantic`、`langchain` 都沒有引進；只有開發測試需要 `pytest`，重建原始 parquet 快照才需要 `pyarrow`。

| 面向 | 零執行期依賴（本專案做法） | 引入大型 RAG 框架（LangChain / LlamaIndex 等） |
|---|---|---|
| **環境重現** | 新機器 5 秒起跑，`clean_room.sh` 幾乎零失敗風險 | 套件版本衝突、相依樹龐大、升級常破壞 API |
| **可讀與除錯** | 每一行檢索打分、HTTP payload、重試邏輯全在眼前 | 抽象層深，出錯時常卡在框架內部堆疊 |
| **功能廣度** | 需自己寫 JSON 驗證、HTTP 退避、向量快取 | 內建數十種 loader、向量庫與框架整合 |

這不是教條式的「永遠不用第三方套件」，而是清楚的工程判斷：**在核心流程只有幾百行程式碼、且高度要求可核對與可重現的場景下，直接寫白話 Python 遠比套框架更穩、更好改**。等真的需要 PDF 版面分析、ANN 向量庫或 Web 伺服器時，再針對該接縫局部引入單一專責套件。

## 23.5 作法改進

1. **將 `SourceAdapter` 改為可註冊表（Registry）**：目前 `pipeline/ingest/service.py` 依 `doc_type`／副檔名分派轉接器；新增更多格式（CSV、Markdown、PDF）時，可改成以 `format` 名稱註冊的 adapter dict，減少 `if/elif` 分支。
2. **為 `ModelClient` 與 `Retriever` 補上 `typing.Protocol`**：目前靠 duck typing 就能替換假模型與不同檢索器；補上輕量 `Protocol` 定義能讓靜態檢查與新貢獻者更快看懂接縫契約。
3. **統一 CLI 與腳本的 HTTP 客戶端**：把 `pipeline/answer/client.py` 與 `scripts/compare_retrievers.py` 的 `_post_json()` 抽成共用標準庫 HTTP helper，共享 429 退避與逾時設定。

## 本章重點

- 清楚的三層分層（`council_rag/`、`pipeline/`、`eval/`）與單向依賴，讓各模組可以獨立開發、單獨測試、局部替換。
- 新場景詞表與規則走 Domain Pack 設定，但全新來源檔案格式應寫在 `pipeline/ingest/adapters.py`，統一轉成內部 `Turn`。
- 契約優先（`validate_manifest`、`validate_chunk_record`、`validate_answer`）讓錯誤在邊界立刻暴露，不往後傳染。
- 零執行期第三方依賴在中小規模、重可重現的 RAG 專案中回報極高，讓整個系統透明、可控、易於 clean-room 重建。

## 練習

1. 檢視 `council_rag/contracts.py` 與 `tests/test_contracts.py`，挑出一條最容易在真實公開資料中踩雷的驗證規則（例如 `meeting_date` 或 `doc_id`），解釋它擋下了什麼潛在 bug。
2. 假設要支援「Markdown 格式的內部技術文件（以 `##` 小節切段）」，在 `pipeline/ingest/adapters.py` 裡設計一個 `markdown_turns(path: Path) -> list[Turn]` 函式介面，決定 `order`、`speaker`、`source_page` 要怎麼填。
3. 列出如果本專案未來真的導入第一個執行期第三方套件（例如 `pypdf` 或 `sqlite-vec`），你會把它封裝在哪個接縫之後，才能維持其餘模組零耦合？

<details>
<summary>參考解答</summary>

1. **真實公開資料中最容易踩雷的契約驗證規則範例**：
   - 以 `meeting_date`（`_DATE = r"^\d{4}-\d{2}-\d{2}$"`）為例：台灣政府與議會上游資料常混用民國年（如 `113/05/17`、`113年5月17日`）、斜線格式（`2024/5/17`）或空字串 `""`。若不在匯入契約強制要求 ISO `YYYY-MM-DD` 或 `null`，後續 SQLite 依 `meeting_date` 做的字典序時間排序（`ORDER BY meeting_date` 與 `first_date()`）就會完全錯亂，且 `coverage.date_min`/`date_max` 會算出錯誤區間。
2. **Markdown 轉接函式 `markdown_turns(path: Path) -> list[Turn]` 設計**：
   - 依 `## ` 標題切出各小節，每個小節轉成一筆 `Turn`：
     - `order`：小節在文件中的出現序號（`1, 2, 3...`），保證 `chunk_id` 可重現。
     - `speaker`：`None`（技術文件無發言者；可把 `## 小節標題` 保留在 `text` 第一行讓索引看得到）。
     - `source_page`：填小節錨點或起始行號範圍（如 `"L12-L48"`），方便核對回原始 Markdown 檔。
     - `printed_page`：`None`。
3. **引入第一個執行期第三方套件的封裝接縫**：
   - 若引入 **`pypdf`**（PDF 解析）：封裝在 `pipeline/ingest/adapters.py` 單一轉接函式內（搭配可選依賴 optional dependency 與延遲 `import`），上層仍只收 `list[Turn]`。
   - 若引入 **`sqlite-vec`**（向量索引）：封裝在 `council_rag/db.py` 與獨立的檢索模組（如 `pipeline/retrieval/vector.py`）後方，維持對外回傳標準 `SearchOutput` / `list[SearchHit]`，讓 `answer/`、`eval/`、`cli.py` 與 81 個單元測試完全零耦合。

</details>
