# 第 2 章 資料與語料

> 對應大綱 2.1–2.4。RAG 的天花板由語料決定：資料長什麼樣子、帶了哪些 metadata、
> 從哪裡來、能不能重建，決定了後面切段、檢索、引用與評測能做到多好。

## 2.1 文件類型：先分類，再決定處理方式

同一批語料裡通常混著三種形態，處理策略完全不同。

### 結構化資料（structured）

有固定欄位，像資料庫的列。議會資料裡的「議案」就是一例：

```
案由：建請於松林街、康泰路路口，設置紅綠燈號誌。
說明：…肇事紀錄…未符設置規定…
議決：無法執行
備註：承辦單位：交通旅遊處
```

- 特性：欄位固定、可精確查詢、適合表格或 JSON。
- 匯入（ingest）策略：逐欄位保留原文，不摘要、不改寫。
- 本專案：`pipeline/ingest/adapters.py` 的 `bill_text()` 把 `案由／說明／審查意見／議決／備註`
  渲染成保留欄位名稱的文字；`load_bill()` 讀 JSON 切片。

### 半結構化資料（semi-structured）

有版面與層級，但內容是自由文字。議事錄是代表：

- 有場次、頁碼、發言者標記、案號。
- 但每一段發言長短不一、主題交錯。
- 匯入（ingest）策略：保留結構標記（發言者、來源頁、印刷頁），其餘原文照存。

### 非結構化資料（unstructured）

純文字或長段落，例如逐字稿的一輪發言。特性是長、口語、主題會跳。

- 匯入（ingest）策略：按發言輪次切，保留 `turn_start`／`turn_end`；
  長發言再按段落切，但不跨發言者合併。

### 為什麼要先分類

| 類型 | 例子 | 主要風險 | 對應策略 |
|---|---|---|---|
| 結構化 | 議案欄位 | 欄位遺失、語意被截斷 | 逐欄位保留、欄位名入文字 |
| 半結構化 | 議事錄 | 頁碼與段落對應錯 | 保留頁碼 metadata |
| 非結構化 | 逐字稿 | 切段太粗或太細 | 依發言輪次切、版本化 |

分類錯了，後面全部都會錯：把議案當長文切，會弄丟「議決」；
把逐字稿當固定長度切，會把一輪發言切成兩半、引用指到半句話。

## 2.2 Metadata 的價值：不是裝飾，是功能

本專案的 SQLite schema（`council_rag/db.py`）把 metadata 分兩層：

**文件層（documents）**

| 欄位 | 用途 |
|---|---|
| `doc_id` | 唯一識別、chunk ID 的前綴 |
| `case_id` | 案件範圍；所有檢索都先過濾這一層 |
| `meeting_id`／`meeting_date` | 場次與日期；跨場分析、時間排序、評測題型組成 |
| `title` | 人類可讀的文件名稱 |
| `doc_type` | `transcript`／`minutes`／`bill`／`other`；驗證「正式決議」的依據 |
| `source_url` | 引用時給讀者的原始連結 |
| `retrieved_at`／`source_revision` | 來源版本與抓取時間 |
| `sha256` | 內容雜湊；判斷是否需要重新 ingest |
| `attribution` | 授權與署名 |
| `raw_file` | 本機原始快照路徑 |

**片段層（chunks）**

| 欄位 | 用途 |
|---|---|
| `chunk_id` | gold evidence 的單位；引用 ID |
| `speaker` | 人名詞表、錨點聚焦、引用顯示 |
| `turn_start`／`turn_end` | 發言輪次；沒有頁碼時的定位 |
| `source_page`／`printed_page` | 來源頁與印刷頁；讀者回查 |
| `original_text` | 給模型與讀者的原文 |
| `search_text` | 正規化後的檢索文字 |

Metadata 的四個實際用途：

1. **範圍控制**：`WHERE d.case_id = ?` 是所有檢索的第一道過濾。
2. **查詢理解**：發言者姓名本身就是詞表；查詢只有人名時，用錨點補主題（`scope_query()`）。
3. **引用與可查證性**：輸出附頁碼與連結，讀者能回到原文。
4. **評測**：題型的單場／跨場判定，就是看 gold evidence 橫跨幾個 `meeting_id`。

反例也是真的：早期人名只存在 `speaker` 欄位、不在索引文字裡，
以議員姓名提問的 Q06 因此檢索不到；後來把人名納入索引與詞表才修好。

## 2.3 來源追蹤與授權：一條可回查的鏈

RAG 的信任來自一條完整的 provenance 鏈：

```
上游公開資料 → 本機快照 → manifest（sha256）→ raw_file → chunk → 引用 → 讀者
```

- **manifest 是契約**：`data/manifest.json` 列出每份文件的 `doc_id`、`sha256`、
  `source_url`、`attribution` 等；`council_rag/contracts.py` 會驗證格式。
- **雜湊是身分證**：`sha256` 同時用於「是否需要重新 ingest」與「內容有沒有被動過」。
- **授權要寫進資料**：逐字稿與議案來自歐噴資料庫（openfun/tw-cc-data），CC BY 4.0，
  需保留署名；議事錄 PDF 的重用條件未明，因此本專案只保留來源連結與本機快照，
  不重散布原檔。
- **公開資料≠沒有個資**：議事錄是公開的，但人名、聯絡方式仍應最小化使用；
  雲端外送前也要確認授權與資料性質（本專案的議事錄片段是公開資料）。

授權與來源不是法律部門的事：它們直接影響你能不能引用、能不能上傳給雲端模型、
以及答案裡要附什麼。

## 2.4 語料快照與可重建性

原則：**原始資料唯讀、快照可重建、版本可追溯。**

| 產物 | 位置 | 是否進版控 | 重建方式 |
|---|---|---|---|
| 上游 parquet | `data/raw/hf/` | 否 | 從 Hugging Face 重新下載 |
| 案例切片 | `data/raw/hsq-songlin/` | 是（小） | `scripts/export_case_snapshot.py`（需 pyarrow） |
| Manifest | `data/manifest.json` | 是 | 由切片與雜湊產生 |
| SQLite 索引 | `var/council.db` | 否 | `python -m council_rag ingest --manifest data/manifest.json` |
| chunks.jsonl | `data/chunks.jsonl` | 否 | ingest 時輸出 |
| 評測報告 | `eval/reports/` | 是 | 重跑 eval |

匯入（ingest）是冪等的：同一份 manifest 重跑不會產生重複片段。但如果**切段程式改了**
（例如 `chunk-v1` → `chunk-v2`），manifest 沒變、文件 sha256 也沒變，
資料庫裡卻是舊切段的片段。本專案真的踩過這個坑：

- 資料庫是 `chunk-v1`，題目的 gold evidence 是 `chunk-v2` 的 ID。
- 檢索評測因此從 7/7 掉到 6/7，embedding 比較也一起失真。
- 重新 ingest 後（片段內容雜湊不同，會觸發更新）才回到 7/7。

教訓：**索引要有版本指紋**。`meta` 表記錄 `chunker_version`、`normalization_version`、
`manifest_sha256`，評測報告也要把它們寫進去；版本不符時應該警告，而不是默默比較。

## 2.5 作法改進

1. **標題納入索引文字**：案號常只在文件標題，不在片段內文；`search_text` 應併入 title，
   否則「乙417號」這類查詢會 miss（擴充題集 Q19 就是這個案例）。
2. **Metadata 驗證**：日期格式、doc_type 白名單、source_url 必填，已在 manifest 契約部分做到；
   可再驗證場次與日期的對應關係。
3. **版本指紋升級為硬性檢查**：eval 前比對 `chunker_version` 與題目集的標註版本，不符就拒絕。
4. **來源轉接器分離**：新格式（PDF、HTML、其他資料庫）寫成 adapter，不汙染 pipeline。
5. **可重建性測試**：clean room 從 manifest＋快照重建索引，確認結果一致。

## 本章重點

- 先分類文件（結構化／半結構化／非結構化），再決定解析與切段策略。
- Metadata 是功能，不是裝飾：範圍、查詢理解、引用、評測都靠它。
- 來源追溯（provenance）鏈要完整：上游 → 快照 → manifest → chunk → 引用。
- 授權與來源要寫進資料，公開資料也要注意個資與重散布條件。
- 索引要有版本指紋；manifest 不變不代表索引沒變。

## 練習

1. 打開 `data/manifest.json`，找出任一份文件的 `sha256`、`source_url`、`attribution`，說明各自用途。
2. 用 `python -m council_rag search --case hsq-songlin --json "松林國小"` 觀察輸出中的 metadata，指出哪幾個欄位會被用在引用上。
3. 想想你的場景：三種文件類型各有哪些？哪一種最容易被切壞？

<details>
<summary>參考解答</summary>

1. **以 `data/manifest.json` 的 `bill-hsq-943ab693-268296` 為例**：
   - `sha256`（`9aa282cb...`）：`ingest` 時驗證原始檔沒有被竄改或下載不全，保證重跑可重現。
   - `source_url`（`https://www.hsinchu.gov.tw/News_Content.aspx?n=2861&s=278177` 或 `268296`）：後端補引用時原樣附出，讓讀者能點回官方原始頁面，絕不由模型捏造。
   - `attribution`（`資料來源：歐噴資料庫（openfun/tw-cc-data），CC BY 4.0…`）：履行開源資料集署名義務並區分上游整理者與原始資料機關。
2. **`search --json` 中用於引用的關鍵 metadata**：
   - 必備回查欄位：`chunk_id`、`doc_id`、`doc_type`（供 V3 判斷能否佐證正式決議）、`meeting_id`、`meeting_date`（供時間排序）、`speaker`、`source_page`、`printed_page`（兩者皆空時退回 `turn_start`）、`source_url`、`original_text`（作為最終輸出的 `excerpt`）。
3. **三種文件類型切壞風險（開放題參考）**：
   - 以企業情境為例：結構化（工單／訂單表）、半結構化（SOP／會議紀錄）、非結構化（客服對話紀錄／Email）。
   - 最容易切壞的通常是**跨頁表格（結構化／半結構化 PDF）**（切段後遺失表頭與單位）與**長對話串（非結構化）**（問答被拆成兩段而失去前後指涉）。

</details>
