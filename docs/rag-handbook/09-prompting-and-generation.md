# 第 9 章 提示工程與生成

> 對應大綱 9.1–9.6。檢索把正確證據搬上桌後，生成決定「答案有沒有寫齊、會不會張冠李戴、該拒答時能不能閉嘴」。
> 本章用本專案從 `prompt-v1` 到 `prompt-v6`、橫跨 7B／14B／32B 與雲端模型的實測，說明提示工程能做什麼、不能做什麼。

## 9.1 上下文組裝：證據排序、標籤與截斷

把檢索到的片段丟給模型，不只是字串拼接；格式與順序會直接影響模型的注意力與引用準確度。

本專案在 `pipeline/answer/prompt.py` 用 XML 標籤把每筆證據包起來，並把關鍵 metadata 明確印在原文之前：

```xml
<evidence id="hsq-20-r6-20251118-am-transcript:t0040-0040">
日期：2025-11-18
發言者：戴志君
文件型別：transcript
來源頁碼：42
原文：...
</evidence>
```

幾個實務細節：
- **邊界清楚**：`<evidence id="...">...</evidence>` 讓模型明確分辨「哪個 id 對應哪段文字」以及「哪裡是資料、哪裡是系統指令」（對抗 prompt injection 的第一道線）。
- **把 metadata 顯式寫出來**：日期、發言者、文件型別（`transcript` vs `bill`／`minutes`）直接貼在片段上，模型才能判斷哪段能當 `formal_decision`，也不必從口語中猜日期。
- **順序與截斷**：證據依相關度排序（最終輸出再由後端依最早引用日期排時間軸）；在第二輪查證（critic）時，既有主張會截短到每則 300 字、missing 最多 10 項，避免重送 8 段證據＋完整答案撞上 context 上限（本專案在 32B 8k context 下就曾在 Q04–Q07 遇到 HTTP 500 `Context size has been exceeded`，調成 16k 並截短既有 claim 後才解決）。

## 9.2 輸出契約：JSON Schema 與欄位語意

自由散文很難做自動化驗證與來源對照。RAG 系統若要求「每句話可回查」，最好的做法是讓模型輸出**固定契約的 JSON**，只產生文字與引用 ID，所有原文、連結、頁碼由後端補齊：

```json
{
  "status": "answered | partial | insufficient",
  "claims": [
    {
      "type": "proposal | agency_response | formal_decision",
      "text": "主張內容（繁體中文、不含網址）",
      "citation_ids": ["chunk_id_1"]
    }
  ],
  "missing": ["缺口說明"]
}
```

三個欄位各自承擔明確語意：
- `status`：區分「完整回答」「只有部分證據」「證據不足」。
- `claims`：強迫模型拆成一則一則可獨立查證的主張，並區分「提案／要求」「機關回應／承諾」「正式決議」。
- `missing`：逼模型在證據不全時說清楚**缺什麼**，而不是把缺口藏在籠統的措辭裡。

## 9.3 決定性：temperature 0 與固定版本

評測與除錯最怕「同一個問題跑兩次、一次對一次錯」。本專案採取三項約束：
1. **`temperature=0`**（`pipeline/answer/client.py`）：盡量壓低抽樣隨機性。
2. **`response_format={"type": "json_object"}`**：向支援的 OpenAI-compatible 服務要求嚴格 JSON；若服務回 400（例如部分本機端點不支援），自動移除此欄位重試一次。
3. **版本寫進報告**：`PROMPT_VERSION`（或 Domain Pack 的 `PromptPack.version`）會自動寫進 `eval/reports/*.json`，確保每一次分數都能追回當時的提示文字。

## 9.4 進階策略：Refine、Critic、子問分解與 Map-Reduce

當單次生成（one-shot）表現不夠好時，常見的四種多步生成策略：

| 策略 | 做法 | 預期好處 | 實際代價與風險 |
|---|---|---|---|
| **一般 Critic（`prompt-v4`）** | 拿第一輪答案＋原證據再問一次「漏了哪些要點」，只補新主張 | 顯著補回次要細節（本專案 32B 從 2/7 升至 4/7） | 多 1 次完整 context 呼叫；可能產生重複 claim 或多餘 `missing` |
| **子問 Critic（`prompt-v5`）** | 在一般 critic 後再加一輪，要求先拆最小子問再逐項檢查 | 針對多時間點、多人名題補漏 | 2 倍 critic 成本，本專案實測停在 4/7，且容易把 `answered` 降成 `partial` |
| **Map-Reduce（`prompt-v6`）** | 先逐筆證據單獨抽取事實（map），再連同證據送進回答（reduce） | 單段長文細節抽得更齊（補到 Q05「沒有下文」、Q02「11/28」） | 每題多 Top-k（8）次抽取呼叫；抽出的背景事實反而讓拒答題 Q09 破功（3/3 → 2/3） |
| **Self-consistency** | 多次採樣（`temperature > 0`）取共識 | 降低偶發幻覺 | 成本倍增且犧牲決定性，不適合本專案嚴格可重現需求 |

本專案的關鍵發現是：**並不是步驟越多、prompt 越長就越好**。`prompt-v4`（單輪 critic）帶來最大跳升，之後繼續疊加 `v5`、`v6`，分數完全停滯，延遲與副作用卻不斷上升。

## 9.5 模型差異：小模型、大模型與雲端模型

在相同 10 題（`eval/questions.jsonl`，Top-8）上，本專案實測橫跨多個量級的模型：

| 設定 | 檢索 | 拒答 | 無效引用 | 禁止主張 | 人工核對（7 題） |
|---|---|---|---|---|---|
| 270M (`gemma3:270m`, 弱 CPU) | - | - | - | - | 失敗（直接抄寫 schema 範例） |
| 7B `prompt-v1` / `v2` | 6/7 | 3/3 | 0 | 0 | 1/7 |
| 14B `prompt-v2` | 6/7 | 1/3 | 0 | 0 | 2/7 |
| 14B `prompt-v3`＋錨點 | 7/7 | 2/3 | 0 | 0 | 3/7 |
| 32B `prompt-v3`＋錨點 | 7/7 | 3/3 | 0 | 0 | 2/7 |
| 32B `prompt-v4`（單輪 critic）＋錨點 | 7/7 | 3/3 | 0 | 0 | **4/7** |
| 32B `prompt-v5`（子問 critic）＋錨點 | 7/7 | 3/3 | 0 | 0 | 4/7 |
| 32B `prompt-v6`（map-reduce＋critic）＋錨點 | 7/7 | 2/3 | 0 | 0 | 4/7 |

另外在 2024 年度語料 6 題抽樣上，免費雲端模型 `nvidia/nemotron-3.5-lightning:free` 拿到人工核對 **2/5**、拒答 **1/1**，暴露的是另一類問題：中英混雜、地名音譯錯誤（把竹北／竹東寫成 `Zhongzheng`/`Zhongtung`）與重複 claim。

這組對照說明三件事：
1. **太小的模型（≤1.5B）連 JSON 契約都守不住**。
2. **模型變大不等於自動更會拒答**：14B 曾比 7B 更愛硬答（1/3），32B 加上 map-reduce 後也會把相關背景硬湊成 `partial`。
3. **自由摘要有天然壓縮慣性**：即使到 32B，長口語逐字稿裡的次要子句仍常在改寫時被省掉。

## 9.6 Prompt 版本管理與 A/B

改 prompt 最忌諱「邊跑邊改、忘了哪個版本對應哪份分數」。本專案的工程紀律：
- 每次結構性改動都升 `PROMPT_VERSION`（`prompt-v1` → `v6`），並把完整演進寫在 `ROADMAP.md` 與 `eval/reports/*.json`。
- v0.2 引入 `PromptPack`（`pipeline/answer/prompt.py`），讓不同場景可以透過 Domain Pack 覆寫 `system`、`map`、`refine`、`refine_subq` 四段提示，而不互相汙染。
- 做 A/B 時只動一個變因：固定資料（`manifest_sha256`）、固定題本（`questions_sha256`）、固定檢索與模型，只比較 prompt 版本。

## 9.7 作法改進

1. **單段原地改寫取代整包 append**：critic 不要每次重灌 8 段原文追加新主張，改為針對「第一輪已引用的少數片段」逐段核對並原地補齊細節，減少重複 claim 與誤降 `partial`。
2. **先抽原文句、再組主張（extractive-first）**：先讓模型標記相關原句，再依原句整理主張，降低自由摘要造成的細節壓縮。
3. **語意去重**：目前 `_merge_extra()` 只用 `normalize(claim["text"])` 做完全字串去重，措辭微調就會留兩條幾乎一樣的主張，應改用字元重疊或改寫合併。
4. **測試不同模型家族（如原生思考型模型）**：在同組題本上比較 Qwen2.5 以外的模型，確認 4/7 究竟是模型天花板還是題目／摘要粒度問題。

## 本章重點

- 上下文組裝要把每筆證據的 `id`、日期、發言者、文件型別與原文明確切開，並留意多輪呼叫的 context 上限。
- 用固定 JSON 契約讓模型只輸出主張與引用 ID，URL 與原文由後端補齊，是可驗證 RAG 的基礎。
- `prompt-v1` 到 `v6` 的實測顯示：單輪 critic（`v4`）性價比最高（32B 2/7 → 4/7、拒答 3/3）；後續疊加子問 critic 與 map-reduce 未突破 4/7，反而拉高成本或傷害拒答。
- 模型變大能提升細節理解，但不能取代明確的契約與版本化評測。

## 練習

1. 對照 `pipeline/answer/prompt.py` 的 `SYSTEM_PROMPT` 規則 7 與規則 9，說明這兩條規則在 Q03（「哪個路口」）與 Q09（「何時完工」）上為何會產生拉扯。
2. 閱讀 `pipeline/answer/service.py` 的 `_merge_extra()`，解釋為什麼 `prompt-v5`/`v6` 在 Q03 與 Q05 會留下語意幾乎相同的重複 claim，並設計一個去重條件。
3. 比較 `eval/reviews/20261218T192608_0800-full.md`（v5）與 `20261218T205001_0800-full.md`（v6），列出 map-reduce 補回了什麼，又付出了哪些代價。
