# 第 22 章 Domain Pack：把場景變成設定

> 對應大綱 22.1–22.4。多數 RAG 專案做完第一個案例後，想換到第二個議題或另一個行業，就得把整個 repo 複製貼上改程式碼。
> 本章說明本專案在 v0.2 引入的 **Domain Pack** 設計：把「場景知識」全部抽進設定檔，讓核心管線一行 Python 都不必改。

## 22.1 什麼該進設定、什麼該留在程式碼

抽設定最怕兩種極端：抽太少（換一個議題就要改 Python），或抽太多（把程式邏輯寫成複雜 DSL 塞進 JSON，難以除錯）。

一條乾淨的切分線是看**「這件事隨領域／案件變，還是隨演算法變」**：

| 留在程式碼（通用引擎） | 抽進 Domain Pack（場景設定） |
|---|---|
| 切段演算法、正規化規則（`norm-v1`）、SQLite schema | 資料來源 `manifest` 路徑、獨立 `db` 路徑 |
| 詞彙評分公式、跨場配額 `diversify()` | 受保護詞、主題錨點（`anchors`）、地點、案號、同義詞表 |
| JSON 契約結構、V1–V6 驗證執行順序 | 主張類型清單（`claim_types`）、哪類主張需正式文件背書（`formal_claim_type`、`formal_doc_types`） |
| LLM 呼叫、重試與補齊引用流程 | 領域專屬提示詞覆寫（`system`、`map`、`refine`、`refine_subq`）與版本號 |
| 評測執行器與報表產生器 | 評測題目集路徑（`eval.questions`） |

還有一條重要原則：**向下相容**。不帶 `--domain` 時，CLI 仍照原本行為讀取 `data/case.json` 與內建預設提示詞，既有測試與腳本完全不受影響。

## 22.2 `domain.json` 的組成

一個 Domain Pack 是一個目錄（慣例放在 `domains/<id>/`），核心檔案是 `domain.json`。對照本專案現有的兩個真實 Pack：

**單案版（`domains/hsinchu-council/domain.json`）**：

```json
{
  "domain_id": "hsinchu-council",
  "name": "新竹縣議會通學安全追蹤",
  "case_file": "../../data/case.json",
  "source": { "manifest": "../../data/manifest.json" },
  "prompts": { "version": "prompt-v6" },
  "answer": {
    "formal_claim_type": "formal_decision",
    "formal_doc_types": ["minutes", "bill"]
  },
  "eval": { "questions": "../../eval/questions.jsonl" }
}
```

**2024 年度版（`domains/hsinchu-council-2024/domain.json`）**：直接指定 `case_id: "hsq-2024"`、獨立資料庫 `"db": "../../var/council-2024.db"`、年度 `manifest-2024.json` 與 93 題 `questions-2024.jsonl`。

幾個設計巧思：
- **相對路徑以 `domain.json` 所在目錄為基準**：移動整個 Pack 目錄不會因為工作目錄不同而找不到檔案。
- **提示詞支援外部檔案或內嵌字串**：`council_rag/domain.py` 的 `_prompts()` 偵測到 `.md` 或 `.txt` 結尾就會讀檔載入，讓長系統提示可以舒服地用 Markdown 編輯與做 git diff。
- **實體詞表可繼承合併**：可先用 `case_file` 載入共用詞表，再由 `entities`（`anchors`、`locations`、`case_numbers`、`protected_terms`、`synonyms`）覆寫或補充；同時保留舊鍵 `schools` 與新鍵 `anchors` 的自動相容。

## 22.3 與程式碼的接縫：Loader、PromptPack 與 AnswerPolicy

Domain Pack 之所以不會把設定檔邏輯滲透到每個模組，靠的是三個輕量、不可變（`frozen=True`）的資料物件當接縫：

1. **Loader（`council_rag/domain.py`）**：
   - `resolve_domain(ref)` 同時接受短 id（`hsinchu-council`）、目錄路徑或 `domain.json` 檔案路徑。
   - `load_domain(ref)` 一次性做完 JSON 驗證、檔案存在性檢查與路徑解析，回傳凍結的 `DomainPack`，失敗時拋出明確的 `DomainError`（CLI 結束碼 3）。
2. **`PromptPack`（`pipeline/answer/prompt.py`）**：
   - 由 `make_prompt_pack(pack.prompt_overrides, pack.prompt_version)` 組裝，沒有覆寫的段落自動退回預設提示；`ask()` 只認 `PromptPack`，完全不知道 `domain.json` 的存在。
3. **`AnswerPolicy`（`pipeline/answer/validate.py`）**：
   - 封裝 `claim_types`、`formal_claim_type`、`formal_doc_types`；`validate()` 依這份政策執行 V1 與 V3，換成法院判決（如 `holding` 必須引用 `judgment`）或企業規章（`official_policy` 必須引用 `handbook`）完全不改驗證器程式碼。

這樣 `pipeline/*` 依然遵守原本的邊界規範——**不需要 import `council_rag/domain.py`**，單元測試也能直接構造 `PromptPack` 或 `AnswerPolicy` 測試。

## 22.4 新場景的五步流程

要把這套 RAG 引擎套用到一個全新領域（例如另一縣市議會、公司內部法務規章、客服知識庫），只需要五步：

1. **準備資料與 manifest**：把原始文件轉成對應格式並凍結 `manifest.json`（含每份檔案的 `sha256`、`doc_type`、`attribution`）。
2. **建詞表與錨點**：在 `domain.json` 的 `entities` 填入該領域不可切碎的專有名詞、案號、錨點與人工同義詞。
3. **覆寫 prompt 與答案政策**：若主張分類不再是議會的 `proposal / agency_response / formal_decision`，寫一份 `system.md` 並在 `answer` 指定新的 `claim_types` 與 `formal_doc_types`。
4. **建立評測題目集**：準備涵蓋單場／跨場／證據不足的 `questions.jsonl`，用 `scripts/audit_questions.py` 驗證 gold ID 與結構無誤。
5. **不改程式碼直接跑全流程**：
   ```bash
   python -m council_rag --domain my-domain ingest
   python -m council_rag --domain my-domain search --case my-case "問題"
   python -m council_rag --domain my-domain eval --mode retrieval
   python -m council_rag --domain my-domain ask --case my-case "問題"
   ```

## 22.5 作法改進

1. **為 `hsinchu-council-2024` 補齊領域詞表**：目前年度 Pack 的 `entities` 尚未填入新竹縣常見鄉鎮、局處與重大計畫的保護詞與同義詞，補上後應能直接改善年度檢索 75/89。
2. **在 `domain.json` 納入檢索與安全政策**：例如預設 `top_k`、`allow_cloud`（非公開資料禁止送外部端點）與 `refine` 開關，讓不同敏感度與規模的場景有各自安全的預設值。
3. **Pack 獨立驗證命令**：新增 `council_rag domain check --domain <id>`，一次檢查 `domain.json`、manifest 雜湊、題本 gold ID 與提示詞載入是否全部合法。

## 本章重點

- Domain Pack 把「隨領域變動的設定」與「通用的 RAG 管線程式」切開，讓新場景不需 fork 程式碼。
- `domain.json` 集中管理資料來源、獨立 DB、實體詞表、提示詞覆寫、答案驗證政策與評測題本，並以相對路徑維持可攜性。
- 透過 `DomainPack` → `PromptPack`／`AnswerPolicy` 兩道薄接縫，`pipeline/*` 保持純粹、不耦合設定檔格式。
- 套用新場景只需固定五步：資料 → 詞表 → prompt／政策 → 題目集 → `--domain` 執行。

## 練習

1. 閱讀 `council_rag/domain.py` 與 `tests/test_domain.py`，說明如果 `domain.json` 同時提供 `case_file` 與 `entities.synonyms`，兩者的合併順序是什麼？
2. 試著為「某公司內部 IT 維運知識庫」設計一份完整的 `domain.json` 草案，定義它的 `doc_type`、`claim_types`、`formal_claim_type`、`formal_doc_types` 與至少 5 個 `protected_terms`。
3. 比較 `domains/hsinchu-council/domain.json` 與 `domains/hsinchu-council-2024/domain.json`，說明為什麼後者必須顯式設定 `db` 欄位而前者不用。

<details>
<summary>參考解答</summary>

1. **`case_file` 與 `entities.synonyms` 的合併順序**：
   - 在 `council_rag/domain.py` 的 `_case()` 中：① 先載入 `case_file` 作為基底字典 `case`；② 依序以 `domain.json` 頂層的 `case_id`、`case_name` 覆寫；③ 針對 `entities.synonyms`，先複製基底的 `case.get("synonyms")` 為 `merged`，再把 `domain.json` 的每個同義詞鍵值覆寫進 `merged[word]`（屬於「鍵層級合併、同名鍵由 `domain.json` 覆寫」，而非整個 `synonyms` 物件被清空）；④ 其他 `entities` 陣列鍵（如 `locations`、`anchors`）則是直接以 `domain.json` 覆寫。
2. **「公司內部 IT 維運知識庫」`domain.json` 草案範例**：
   ```json
   {
     "domain_id": "it-ops-kb",
     "name": "內部 IT 維運知識庫",
     "case_id": "it-ops",
     "db": "../../var/it-ops.db",
     "entities": {
       "protected_terms": ["Kubernetes", "VPN", "SSO", "PostgreSQL", "Terraform", "Runbook"],
       "synonyms": { "單一登入": ["SSO"], "備援切換": ["failover", "主從切換"] }
     },
     "prompts": { "version": "it-ops-v1", "system": "system.md" },
     "answer": {
       "claim_types": ["workaround", "incident_note", "approved_runbook"],
       "formal_claim_type": "approved_runbook",
       "formal_doc_types": ["runbook", "policy"]
     },
     "source": { "manifest": "manifest.json" },
     "eval": { "questions": "questions.jsonl" }
   }
   ```
3. **為何 `hsinchu-council-2024` 必須顯式設定 `db` 而單案版不用**：
   - 單案版 `hsinchu-council` 使用系統預設資料庫 `var/council.db`，因此省略 `db` 欄位就會自然對應預設路徑。
   - 2024 年度語料與單案語料包含重疊的逐字稿文件（相同 `doc_id`），而 SQLite `documents.doc_id` 是單一主鍵、只能對應單一個 `case_id`（決策 D7）；因此年度 Pack 必須顯式設定 `"db": "../../var/council-2024.db"` 以獨立資料庫隔離，避免匯入年度資料時覆蓋掉單案 `hsq-songlin` 的歸屬。

</details>
