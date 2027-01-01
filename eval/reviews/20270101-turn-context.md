# Turn-context（small-to-big）A/B 紀錄（2027-01-01）

- 分支：`feat/turn-context-expansion`
- 模型：`nvidia/nemotron-3.5-super-vl:free`（OpenRouter）
- 子集：`eval/questions-2024-turnctx.jsonl`，8 題 gold 為長切段（`:s1`，同一發言輪次被切成多段）
- 實驗：`eval --mode full --turn-context`；對照年度報告 `eval/reports/20261221T150253_0800-full.json` 中同題結果。

## 狀態變化

| 題目 | 一般 | turn-context | 觀察 |
|---|---|---|---|
| Q042 | partial | partial | 仍漏消防廳舍與勤休細節 |
| Q051 | answered | answered | 無明顯差異 |
| Q052 | answered | answered | 無明顯差異 |
| Q060 | partial | partial | 主張 19→23，上下文膨脹、混入其他日期長發言，焦點變散 |
| Q061 | partial | **answered** | 20 米→40 米、40 幾→60 幾公頃等要點完整 |
| C03 | answered | answered | 主張 18→12，較精簡 |
| C14 | answered | answered | 主張 7→6 |
| C16 | partial | **answered** | 補齊代理教師與甄試爭議要點 |

## 結論

- 8 題中 2 題改善、無狀態退化；但擴展所有命中片段的完整輪次會增加上下文量，Q060 出現雜訊與主張膨脹。
- 作為**選擇性旗標 `--turn-context`** 保留，預設關閉；不直接改變正式管線。
- 後續若要產品化，應限制擴展數量（例如只擴展前 3 個命中）或改為 parent-child 索引，避免 top-8 全部擴展造成膨脹。

報告：`eval/reports/20270101T222346_0800-full.json`／`.md`。
