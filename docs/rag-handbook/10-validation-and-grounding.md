# 第 10 章 驗證與 Grounding

> 對應大綱 10.1–10.5。提示詞是「勸導」，程式驗證才是「護欄」。
> 在本專案的架構裡，模型是唯一不可信任、非決定性的元件；所有進入使用者眼前的結構、引用 ID、決議資格與連結，都必須先過後端驗證器。

## 10.1 Schema 驗證與型別檢查

不要相信模型一定會乖乖回傳你要的 JSON，即使開了 `response_format={"type": "json_object"}` 也一樣——模型仍可能缺欄位、把 `claims` 寫成字串、把 `status` 寫成不在允許清單裡的值，或像本專案實測 `gemma3:270m` 時那樣，把 schema 範例字串原封不動抄回來。

本專案把驗證拆成六道固定順序的閘門 **V1–V6**（`pipeline/answer/validate.py`），第一關 **V1** 負責結構與型別：
- 回傳內容可被 `json.loads()` 解析且頂層為 `dict`。
- 必備欄位 `status`、`claims`、`missing` 存在且型別正確。
- `status` 屬於 `{"answered", "partial", "insufficient"}`。
- 每筆 claim 的 `type` 屬於 `policy.claim_types`（預設為 `proposal`、`agency_response`、`formal_decision`）。

搭配最後兩關 **V5／V6**：
- **V5（禁止網址）**：主張文字不得含 `http://`、`https://`、`www.`，防止模型捏造或猜測連結；所有 `source_url` 一律由後端從 SQLite 查表補上。
- **V6（長度上限）**：單則 claim 不超過 500 字、`missing` 不超過 20 項，避免模型陷入重複迴圈吐出失控長文。

## 10.2 引用驗證：每個主張必須對到檢索到的 Chunk

Grounding（落地／有憑有據）的第一條鐵律是：**沒有引用，就沒有主張；引用必須來自本次供給的證據**。

**V2** 做的就是這件事：

```python
evidence_ids = {h.chunk_id for h in evidence}
for i, claim in enumerate(claims):
    ids = claim["citation_ids"]
    if not ids:
        raise AnswerValidationError("claim_without_citation", ...)
    unknown = [cid for cid in ids if cid not in evidence_ids]
    if unknown:
        raise AnswerValidationError("unknown_citation", ...)
```

這套規則看似簡單，效果卻極其穩定：
- 在本專案跨 7B／14B／32B 與雲端模型的所有 full 評測中，**無效引用全程維持 0**。
- 後端接著用 `db.chunks_by_ids()` 把每筆 `citation_ids` 對應的 `original_text`、`meeting_date`、`speaker`、`doc_type`、`source_page`、`printed_page`、`source_url` 填進最終輸出的 `citations` 字典，並依引用日期排序主張。

**務必分清兩件事**：
- **引用 ID 有效（程式可自動驗）**：模型引用的 ID 真的在本次證據裡。
- **語意支持（較難自動驗）**：那段原文真的支持這句主張的內容（例如 7B 在 Q05 曾引用 2025 年的 `t0009`，主張內文卻寫成 2024 年）。

所以母規格明確規定：**引用 ID 驗證與語意支持分開驗**，前者靠 V2 百分之百擋下，後者由人工抽核（或未來加上獨立 NLI／查核模型）。

## 10.3 拒答：證據不足時說不知道

對查證型 RAG 而言，**不知道時硬答比答不完整更危險**。本專案在三個層次建立拒答機制：

1. **檢索零命中短路（不呼叫模型）**：`pipeline/answer/service.py` 發現 `search_out.hits` 為空時，根本不送 LLM，直接回傳 `status="insufficient"`、`claims=[]`、`missing=["已收錄來源未找到相關片段"]`。
2. **狀態一致性檢查（V4）**：
   - `insufficient` 時 **`claims` 必須為空**。
   - `answered` 時必須**至少有一則 claim 且 `missing` 為空**。
   - `partial` 時 **`missing` 不得為空**（逼模型交代缺口）。
3. **明說「資料涵蓋不足」而非「沒有發生」**：最終輸出永遠附上本案的 `coverage: {documents, date_min, date_max}`，讓使用者知道「找不到」是指「已收錄的 5 份文件（2024-05 至 2025-11）裡沒有」，而不是系統宣稱事實不存在。

實務上最難的不是零命中，而是**「有高度相關背景、但沒有問到的具體事實」**（例如 Q09 問工程何時完工，證據裡滿滿都是施工進度與查核日期，但就是沒有完工日）。這也是 14B 與 32B map-reduce 在 Q09 偶爾破功的原因——只要模型硬塞一則「進度」進 `claims` 並標 `partial`，V4 會認為格式合法。這顯示格式驗證無法完全替代語意相關性閘門。

## 10.4 主張分類：提案／要求 vs 機關回應 vs 正式決議

議事追蹤最容易誤導讀者的錯誤，是**把議員的提案或官員口頭承諾當成議會正式決議**。

**V3** 把這個領域規則寫死在程式裡，而不是只靠提示詞拜託模型：

```python
for claim in claims:
    if claim["type"] == policy.formal_claim_type and not any(
        doc_type[cid] in policy.formal_doc_types for cid in claim["citation_ids"]
    ):
        dropped += 1
        continue
    kept.append(claim)
```

- 只有當引用裡至少包含一份 `doc_type` 為 `minutes`（會議紀錄）或 `bill`（議案）的證據時，主張才允許標為 `formal_decision`。
- 若模型拿純逐字稿（`transcript`）硬標 `formal_decision`，V3 不會直接讓整個請求崩潰，而是**自動移除該主張、將 `answered` 降級為 `partial`，並在 `missing` 與 `warnings` 加註「缺少正式議事紀錄佐證」**。
- v0.2 把這組規則抽成 `AnswerPolicy`（`pipeline/answer/validate.py`），換到其他領域（如法規或醫療指引）時，只要透過 Domain Pack 改設定即可，不需修改驗證器程式碼。

靠著 V3，本專案所有真實模型評測的**「提案當決議／禁止主張」全程維持 0**。

## 10.5 驗證失敗的降級策略

驗證失敗時，最糟的做法是「算了，直接把模型講的純文字印出來給使用者」——那等於把所有防線拆掉。本專案對不同層級的失敗定義了清楚且可預測的退路：

1. **HTTP 400（不支援 `response_format`）**：`OpenAIClient` 自動拿掉 `response_format` 重試一次。
2. **第一輪輸出違反 V1／V2／V4／V5／V6**：把具體錯誤訊息（例如 `unknown_citation` 或 `status_inconsistent`）附在對話尾端，**要求模型修正並重試一次**（僅一次，避免無限迴圈）。
3. **重試後仍違反契約**：絕不降級為無引用猜答，CLI 回傳結束碼 **5** 並在 stderr 輸出結構化錯誤；評測執行器則將該題記為 `status="error"`。
4. **模型服務不可用或逾時**：CLI 回傳結束碼 **4**。
5. **第二輪 Refine（critic）失敗**：`_one_refine()` 捕捉 `AnswerValidationError` 後直接略過，**保留已經通過驗證的第一輪答案**，不會讓加分用的 refine 拖垮整題。

## 10.6 作法改進

1. **語意支持與日期一致性自動檢查**：在 V2 之後增加輕量規則檢查——若 claim 文字提到明確年份／日期（如 `2024年`），比對所引用片段的 `meeting_date` 與原文是否出現該年份，直接攔截 Q05 曾出現的「引 2025 寫 2024」錯誤。
2. **把 V3 改為降級分類或標記提示**：目前 V3 直接移除無正式紀錄佐證的 `formal_decision`；在某些場景也可評估保留事實但強制降為 `agency_response` 並加註警語，端看產品容忍度。
3. **加入相關性閘門（Relevance Gate）輔助拒答**：在生成前或 V4 前獨立判斷「證據是否直接回答題幹目標屬性（如日期／金額／廠商）」，減少 Q09 這類背景干擾導致的假 `partial`。
4. **區分「引用層驗證」與「NLI 蘊含驗證」**：未來在充裕算力下，可用輕量 NLI 模型抽核 claim 是否真被引用原文所蘊含。

## 本章重點

- 提示詞只能引導，後端驗證器（V1–V6）才是零容忍的硬護欄。
- 引用 ID 驗證（V2）與領域規則（V3：正式決議須有官方議事紀錄佐證）讓本專案全程維持 **0 無效引用、0 提案當決議**。
- 必須區分「引用 ID 有效」與「語意真的支持」，後者目前靠人工核對，不可誤把格式過關當成事實正確。
- 降級策略有明確底線：主流程重試一次失敗就回錯（結束碼 5），絕不降級成無引用猜答；附加的 refine 失敗則安全保留原答案。

## 練習

1. 閱讀 `pipeline/answer/validate.py`，說明 V1–V6 的執行順序為什麼把 V3（移除無佐證決議）放在 V4（狀態一致性）之前；如果對調會發生什麼問題？
2. 查閱 `tests/test_answer.py`，找出測試 V2、V3、V4、重試一次與逾時的假模型案例，並想一個目前尚未被測試覆蓋的邊界情境。
3. 假設要把這套系統套用到「公司內部政策問答」，規定「正式生效規定」只能引用 `doc_type="policy"`、不能引用 `doc_type="slack"`，你會怎麼透過 `AnswerPolicy` 設定而不改 `validate.py`？

<details>
<summary>參考解答</summary>

1. **為什麼 V3 必須排在 V4 之前**：
   - V3 會**修改 `claims`、`status` 與 `missing`**（移除無 `minutes`/`bill` 佐證的 `formal_decision`、若原本為 `answered` 則降成 `partial` 並把理由加進 `missing`）。
   - 如果把 V4（狀態一致性）排在 V3 之前，會出現兩種漏洞：① 原本狀態是 `answered` 且只有 1 則無佐證的 `formal_decision`，先過 V4 通過、再被 V3 刪光主張，最後可能輸出 `partial` 但 `claims=[]`（甚至未察覺狀態已經被改動）；② 若把 V3 放在 V4 之前，就能先完成合法性修剪，再由 V4 統一保證最終送出的 `(status, claims, missing)` 一定滿足狀態契約。
2. **`tests/test_answer.py` 假模型案例與待補邊界**：
   - 現有測試已涵蓋：正常補引用與排序、V2 無效引用重試一次成功／兩次失敗、V3 逐字稿標 `formal_decision` 降為 `partial`、V4 狀態不一致、V5 含網址、逾時 `ModelError`、refine 壞輸出保留原答案。
   - **可補的邊界情境**：① 所有 claims 都是無佐證的 `formal_decision`，經 V3 全數移除後變成 `partial` 且 `claims=[]` 時，是否應改降為 `insufficient`；② `citation_ids` 含重複 ID（如 `["id1", "id1"]`）時的去重行為；③ V6 超過 500 字或 `missing` 超過 20 項的觸發路徑。
3. **公司內部政策問答的 `AnswerPolicy` 設定（免改 `validate.py`）**：
   - 在該領域的 `domain.json` 寫入：
     ```json
     "answer": {
       "claim_types": ["discussion", "guideline", "official_policy"],
       "formal_claim_type": "official_policy",
       "formal_doc_types": ["policy"]
     }
     ```
   - `load_domain()` 會將其組裝成 `AnswerPolicy(claim_types=("discussion", "guideline", "official_policy"), formal_claim_type="official_policy", formal_doc_types=frozenset({"policy"}))`，V3 自動擋下所有只引用 `slack` 的 `official_policy` 主張。

</details>
