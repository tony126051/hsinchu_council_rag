# Roadmap 狀態

更新：2026-12-22
狀態：**M3 驗收通過（2026-12-22）**：2026-12-21 以 `nvidia/nemotron-3.5-super-vl:free` 重跑 official 10 題 full 評測達標，Tony 確認通過。v0.2 增補持續進行：Domain Pack 設定層、雲端 embedding 比較、2024 年度語料與 108 題評測集。
規格：`hsinchu-council-rag-impl-spec-v0.1.md`（定義）、`hsinchu-council-rag-spec-v0.1.md`（母規格）

## 里程碑

| 關卡 | 狀態 | 說明 |
|---|---|---|
| M0 選案與契約凍結 | **完成** | Tony 選定 A（松林國小）；manifest 凍結 5 份文件；契約 v0.1 定稿 |
| M1 平行開發 | **完成** | ingest／retrieval／answer／eval 與 CLI 可執行；67 測試；README、demo、clean-room 已驗證 |
| M2 接真資料 | **完成** | 真實資料 ingest（504 片段）；retrieval 評測 6/7；三題煙霧測試（有答案／跨場／證據不足）在 Apple M5／32GB 以 Qwen2.5-7B-Instruct Q4_K_M 完成，引用可回查 |
| M3 驗收 | **通過**（2026-12-22） | 2026-12-18 首次驗收未通過（full 九種設定皆未達「回答正確且引用支持 ≥6/7」，人工核對 1/7–4/7）。2026-12-21 以 `nvidia/nemotron-3.5-super-vl:free` 重跑：檢索 7/7、拒答 3/3、無效引用 0、人工核對 7/7；Tony 於 2026-12-22 確認通過。報告在 `eval/reports/`、核對紀錄在 `eval/reviews/` |

## 模組狀態

| 模組 | 負責 | 狀態 | 備註 |
|---|---|---|---|
| manifest／原始快照 | A | 完成 | `data/manifest.json`、`data/raw/hsq-songlin/`、`scripts/export_case_snapshot.py` |
| ingest | A | 完成 | 5 份文件 → 504 片段；重跑冪等；sha256 驗證 |
| 檢索 baseline | B | 完成 | 受保護詞（含人名詞表）＋CJK n-gram＋instr；跨場上限；決定性排序 |
| 回答與引用 | C | 完成（程式） | 提示契約、V1–V6、引用補齊；真模型已實跑，無無效引用 |
| 評測 | D | 完成（程式） | 10 題；retrieval 6/7；full 真模型已跑並完成人工核對 |
| CLI | Integrator | 完成 | `ingest`／`search`／`ask`／`eval`；v0.2 另加 `--domain` |

## v0.2 增補（2026-12-19）

- **Domain Pack**：`council_rag/domain.py`、`domains/<id>/domain.json`、CLI `--domain`；詞表、prompt、答案驗證政策、題目集、manifest 與 db 路徑都可設定。格式見 `domains/README.md`，實作細節見實作規格 §16。
- **雲端比較**：Voyage voyage-4 純 embedding 5/7、voyage-4-large 6/7、`rerank-2.5` 7/7；均未超越關鍵字 baseline 7/7（詳見下節）。
- **年度語料（2024）**：`data/manifest-2024.json`（1,883 份文件）、獨立 `var/council-2024.db`（5,143 片段、13 MB）、`eval/questions-2024.jsonl` 108 題，retrieval 79/104（單場 74/84、跨場 6/20）。
- **題目集 v2**：`eval/questions-v2.jsonl` 21 題，retrieval 15/16。
- **full 重跑（2026-12-21，`nvidia/nemotron-3.5-super-vl:free`）**：10 題 official 集檢索 7/7、拒答 3/3、無效引用 0、禁止主張 0；人工核對 7/7 → 達到 M3 門檻，Tony 於 2026-12-22 確認通過。報告 `eval/reports/20261221T073845_0800-full.*`、核對 `eval/reviews/20261221T073845_0800-full.md`。
- **年度 full 評測（2026-12-21，108 題）**：檢索 79/104、拒答 4/4、無效引用 0、禁止主張 0；狀態 answered 69／partial 24／insufficient 15、error 0。11 題應答卻拒答：7 題是檢索未命中（拒答合理）、4 題有證據卻拒答（Q066、Q071、Q073、Q080）。
- **年度抽樣人工核對（2026-12-23，30 題）**：pass 6、partial 20、fail 1、合理拒答 3、不當拒答 0。主因是檢索漏 gold（召回），其次是已引用片段擷取不全；無幻覺引用。明細 `eval/reviews/annual-sample-20261221/`。
- **Turn-context 實驗（2027-01-01）**：新增 `--turn-context`（命中片段擴展成完整發言輪次），8 題長切段子集 A/B：Q061、C16 由 partial 變 answered，其餘未退化；Q060 上下文膨脹（19→23 主張）。保留為預設關閉的實驗旗標，產品化前需限制擴展數量或做 parent-child 索引。紀錄 `eval/reviews/20270101-turn-context.md`。
- **答案品質與過濾（2026-12-20）**：主張去重；可選中文比例護欄（Domain Pack `answer.min_cjk_ratio`，年度 pack 設 0.2）；檢索支援 metadata 過濾（`--doc-type`、`--date-from`、`--date-to`、`--speaker`）。
- **題目集複核（2026-12-20）**：108 題逐題檢查（自動訊號＋讀 gold）；修正 Q031、Q053、Q058、Q064、Q080，其餘保留。紀錄 `eval/reviews/20261220-questions-2024.md`。
- **年度規模比較（voyage-4-large＋input_type，chunk-v3，108 題）**：baseline 79/104、embedding **92/104**、hybrid（RRF）91/104、rerank-2.5（對 baseline 候選 12 重排）82/104；跨場 20 題則是 baseline 6/20、embedding 8/20、hybrid 7/20。純 embedding 在年度語料上大幅勝過關鍵字 baseline（小題集則相反）；rerank 只能重排既有候選，無法補回 baseline 漏掉的召回。
- **子問改寫實驗（H1）**：跨場 20 題，用模型改寫成 1–3 個子查詢並以 RRF 合併，結果 baseline 5/20、embedding 6/20、hybrid 6/20（未改寫為 6/8/7）→ **H1 不成立**，不納入產品。觀察：改寫會加入幻覺詞，多清單融合也會把 gold 擠出 top-8。工具保留在 `scripts/compare_retrievers.py --rewrite`（結果快取於 `var/rewrites-*.json`）。
- **聯集 rerank 實驗**：候選 = baseline∪embedding（各 6，文件截斷 300 字），跨場 20 題 rerank 6/20（baseline 6、embedding 8、hybrid 7）→ 無增益。受免費層單次請求 token 上限影響只能縮小候選，結論保留；綁付款方式後可重跑。
- **深度 rerank 實驗**：embedding Top-40（截斷 300 字、每批 20、分批合併分數）交給 rerank-2.5，跨場 20 題 **5/20**，低於 embedding 8/20 → 無增益。診斷顯示 41 個 gold 片段有 26 個已在 Top-8、11 個在 Top-50 內，瓶頸是召回；但 reranker 沒有把候選拉回前 8。
- **full 抽樣（6 題）**：檢索 5/5、拒答 1/1、無效引用 0、禁止主張 0；人工核對 2/5（Q006、Q038）。報告 `eval/reports/20261219T135728_0800-full.*`、核對紀錄 `eval/reviews/20261219T135728_0800-full.md`；模型 `nvidia/nemotron-3.5-lightning:free`。
- **chunk-v3**：文件標題納入 `search_text`（案號只在標題的問題修好）；retrieval：單案 7/7、題目集 v2 16/16、年度 75/86（原 71/86）。
- **測試**：81 passed。

## 評測現況

- 題目集：`eval/questions.jsonl`（4 單場、3 跨場、3 證據不足）。
- 檢索 Top-8 完整證據命中：**7/7（達 ≥6/7 門檻）**（2026-12-18，錨點擴充後）。
  - 規則：查詢含發言者姓名但沒有校名／地點時，自動補上校名聚焦本案（`pipeline/retrieval/search.py` 的 `scope_query`）。
  - 先前的缺口是 Q06（以議員姓名提問）；人名已納入索引（chunk-v2）與人名詞表，錨點規則補上主題範圍後命中。
- full 評測（2026-12-18，Apple M5／32GB，llama.cpp b13435，`qwen2.5-7b-instruct-q4_k_m`，Metal，top-k 8，prompt-v1）：
  - 檢索完整命中 6/7（pass）、拒答 3/3（pass）、無效引用 0、提案當決議／禁止主張 0。
  - 回答正確且引用支持（人工核對）：完整且正確 1/7（Q01）；有回答但缺漏 5/7（Q02、Q03、Q04、Q05、Q07）；只回答一半 1/7（Q06，何智達段未被檢索到）。主要缺口是回答不完整，Q05 另有一處年份錯誤。
  - 報告：`eval/reports/20261218T130220_0800-full.json`／`.md`（含人工核對清單）。
- full 評測九種設定總表（同一題本、top-k 8；人工核對分母為 7 題有答案題）：

  | 設定 | 檢索 | 拒答 | 無效引用 | 禁止主張 | 人工核對 |
  |---|---|---|---|---|---|
  | 7B `prompt-v1` | 6/7 | 3/3 | 0 | 0 | 1/7 |
  | 7B `prompt-v2` | 6/7 | 3/3 | 0 | 0 | 1/7 |
  | 14B `prompt-v2` | 6/7 | 1/3 | 0 | 0 | 2/7 |
  | 14B `prompt-v3` | 6/7 | 2/3 | 0 | 0 | 2/7 |
  | 14B `prompt-v3`＋錨點檢索 | 7/7 | 2/3 | 0 | 0 | 3/7 |
  | 32B `prompt-v3`＋錨點檢索 | 7/7 | 3/3 | 0 | 0 | 2/7 |
  | 32B `prompt-v4`（第二輪查證）＋錨點檢索 | 7/7 | 3/3 | 0 | 0 | 4/7 |
  | 32B `prompt-v5`（一般＋子問 critic）＋錨點檢索 | 7/7 | 3/3 | 0 | 0 | 4/7 |
  | 32B `prompt-v6`（map-reduce＋critic）＋錨點檢索 | 7/7 | 2/3 | 0 | 0 | 4/7 |
  | `nemotron-3.5-super-vl:free` `prompt-v6`＋錨點檢索 | 7/7 | 3/3 | 0 | 0 | 7/7（代理核對，待 Tony 確認） |

  - 結論：未達門檻。引用驗證穩定（0 無效引用）。錨點檢索讓檢索滿分；第二輪查證（critic pass）把 32B 從 2/7 提升到 4/7（補到 11/28 查核、說明會）；子問 critic（v5）與逐筆抽取 map-reduce（v6）都沒有突破 4/7。剩餘缺漏集中在 Q03、Q05、Q06 的次要細節與 Q09 拒答。
- 較弱的機器（Linux，CPU 無 AVX2）實測：`gemma3:270m` 在 top-k 4、逾時 600 秒下耗時 3 分 19 秒，兩次嘗試皆 `invalid_schema`（模型原樣抄出 schema 範例字串）；`qwen2.5:1.5b` 無回應。該機器不適合跑 7B–8B。
- 拒答、無效引用、提案當決議：無效引用 0、禁止主張 0 在所有設定皆成立；拒答在 7B 與 32B（v3–v5）達 3/3，14B 與 32B map-reduce（v6）為 1/3–2/3（假模型測試亦通過）。
- Embedding／BM25 比較（同一組 10 題；Top-8 完整證據命中）：
  - 關鍵字 baseline（含錨點）：**7/7**。
  - bge-m3 純 embedding（llama.cpp Q8_0，Apple M5 Metal，1024 維）：**5/7**（Q05、Q06 未命中）。
  - BM25（CJK bigram，k1=1.2、b=0.75）：**4/7**（Q05、Q06、Q07 未命中）。
  - 先前 OpenRouter 沒有 embedding 模型、本機 Ollama `bge-m3` 只有 3.9 tokens/s；本次已在 M5 上用 llama.cpp 完成全量 504 片段 embedding（`var/embeddings-bge-m3.json` 快取）。
  - 結論：純 embedding／BM25 都未勝過關鍵字 baseline，維持 baseline；混合（RRF）或 reranker 未測。
  - 雲端選項：Voyage AI（`--base-url https://api.voyageai.com/v1`）實測 voyage-4 純 embedding **5/7**（Q05、Q06 未命中），voyage-4-large **6/7**（Q06 未命中），都未勝過關鍵字 baseline（7/7）；加 `input_type` 對 voyage-4 仍 5/7；RRF 混合：voyage-4 5/7（對半分會把 baseline 命中擠出 top-8）、voyage-4-large 在 chunk-v3 下 7/7（權重 1–5 同分，與 baseline 相同，無增益）；rerank-2.5 對 baseline 候選 20 重排後 7/7（無退化、也無增益）。免費層 3 RPM／10K TPM，需 `--batch 8 --pause 21`。
- 題目集擴充：`eval/questions-v2.jsonl`（21 題＝原 10 題＋9 題有答案＋2 題證據不足），retrieval **15/16**；稽核工具 `scripts/audit_questions.py`（gold ID 存在、組成、重複）。
- 年度語料（2024，`hsq-2024`，獨立 DB）：1,883 份文件（35 場逐字稿、17 份會議摘要、1,831 筆議案）→ 5,143 片段；`eval/questions-2024.jsonl` 108 題（草擬 80、種子 4、跨場 20、證據不足 4），gold 涵蓋 30 場，retrieval **79/104**（單場 74/84、跨場 6/20）。
  - 限制：上游議案沒有日期與會議代碼（全數納入並標註）；跨場題僅 2 題；年度 pack 尚無錨點詞表，檢索仍有調校空間。
  - 草擬工具：`scripts/draft_questions.py`；草稿保留在 `eval/questions-2024-draft*.jsonl`（含檢索排名，供人工篩選）。

## 決策紀錄

| 編號 | 決策 | 日期 |
|---|---|---|
| D1 | 案件：A 松林國小（`hsq-songlin`） | 2026-12-17 |
| D2 | **模型：local**。原定在 Mac Pro 5,1／32GB 執行；2026-12-18 實際在 Apple M5／32GB 以 llama.cpp 跑完煙霧測試與 full 評測，試過 `qwen2.5-7b-instruct-q4_k_m`、`qwen2.5-14b-instruct-q4_k_m`、`qwen2.5-32b-instruct-q4_k_m`（32B 約 12 tok/s）。較弱的 Linux 開發機（CPU 無 AVX2）只跑 retrieval 與假模型測試 | 2026-12-18 |
| D3 | 會議紀錄授權：未明，只保留連結與本機快照 | 2026-12-17 |
| D4 | embedding：已在 Apple M5 以 llama.cpp 跑 bge-m3 全量比較，純 embedding 5/7 低於關鍵字 baseline 7/7（BM25 4/7），不加入；混合檢索或 reranker 留待後續 | 2026-12-18 |
| D5 | gold evidence：chunk ID，切段版本變更即重新標註 | 2026-12-17 |
| D6 | 可重用設定層：Domain Pack（`domains/<id>/domain.json`）＋CLI `--domain`；不帶時維持原行為 | 2026-12-19 |
| D7 | 年度語料使用獨立 DB（同一 `doc_id` 不能屬於兩個 case）；議案無日期仍全數納入並標註 | 2026-12-19 |
| D8 | 公開議事紀錄可送雲端模型／embedding（Tony 確認無外流考量） | 2026-12-19 |

## v0.1 結案結論（2026-12-18）

- **結案判定**：v0.1 正式收在 **M3 未通過（人工核對最高 4/7，未達 ≥6/7）**；依母規格第 4 節保留原題與門檻，不為達標中途調整評測集。
- **已達標防線**：純本地關鍵字＋錨點檢索達 **7/7**（勝過 bge-m3 純 embedding 5/7 與 BM25 4/7）；九種設定皆 **0 無效引用、0 提案當決議／禁止主張**；拒答可達 **3/3**。
- **最佳基準組態**：**32B（`qwen2.5-32b-instruct-q4_k_m`）＋ `prompt-v4`（單輪 critic）＋ 錨點檢索**（檢索 7/7、拒答 3/3、違規 0、人工 4/7）。後續 `prompt-v5`（子問 critic）與 `prompt-v6`（map-reduce）皆未突破 4/7，且 v6 推論成本高、Q09 拒答退回 2/3。
- **瓶頸定位**：提示工程與同家族模型擴容已達邊際上限。剩餘缺口來自：(1) 自由摘要在長口語發言中仍會壓縮次要細節（Q05「用路人安全」、Q06「實體人行道被拆除」）；(2) 題幹字面範圍與 `expected_facts` 粒度落差（例如 Q03 僅問路口，同一段證據在 Q05 有成功抽出「沒有下文」）。

## 下一步（v0.2 方向）

1. ~~三題煙霧測試~~（完成 2026-12-18）。
2. ~~`eval --mode full` 10 題與人工核對~~（完成 2026-12-18，共九種設定）。
3. ~~M3 驗收~~：**未通過（2026-12-18）**，v0.1 就此結案。
4. **v0.2 建議方向**（升版重立，不改 v0.1 成績）：
   - **評測分層與校準**：拆開「題幹直接正確率」與「要點召回率（細項分子／分母）」，並對齊題幹與 `expected_facts`。
   - **輸出呈現補位**：在主張旁直接附帶／高亮引用原文關鍵句，降低對單句摘要字字不漏的依賴；預設流程維持單輪 critic（`--map-reduce` 保留為選配）。
   - **架構與模型對照**：評估離線案件時間線、不同模型家族（如思考型模型）或混合檢索／reranker（如 `bge-reranker-v2-m3`）。
5. （v0.2）年度語料調校：年度 pack 加 protected terms、文件標題併入 `search_text`、加權 RRF、跨場題擴充。
6. （v0.2）90 題草擬題人工複核，以及年度語料的 full 評測抽樣。
