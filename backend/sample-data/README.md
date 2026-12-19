# B 模块后端开发样例

这些样例用于 B 模块独立回归和接口联调，均明确标注为**后端开发样例**，不代表正式论文案例、真实 OCR 输出或 A 队员确认的科研金标准。

## peak_rule.json

- x 列：`dt_ns`（单位 `ns`）
- y 列：`counts`（单位 `counts`）
- x 区间：闭区间 `10 <= dt_ns <= 20`
- 操作：`peak = max(counts)`
- 容差：相对 2.0%

## 样例清单

| 文件 | 用途 | 运行参数 | 预期状态 | 关键位置字段 |
|---|---|---|---|---|
| `peak_normal.csv` | 正常数据 | 报告值 `4.80` | `passed` | 数据行 `peak_data_row=4`，CSV 物理行 `peak_csv_line=5` |
| `peak_xlsx_normal.xlsx` | 与正常 CSV 等价的 Excel | 报告值 `4.80` | `passed` | 工作表 `peak_normal`，行 `peak_worksheet_row=5`，单元格 `peak_cell=B5` |
| `peak_different.csv` | 报告值存在差异 | 报告值 `4.80` | `different` | 复算峰值 `4.20`，差异超出 2% |
| `peak_empty_range.csv` | 空区间 | 区间 `30 <= dt_ns <= 40` | `not_evaluable` / `empty_range` | 无数据来源行 |
| `peak_missing_column.csv` | 缺少目标列 | 规则仍映射 `counts` | `not_evaluable` / `missing_column` | 返回缺失列名 |
| `peak_invalid_value.csv` | 选区内非法值 | 报告值 `4.80` | `not_evaluable` / `non_numeric_value` | 错误详情同时给出数据行与 CSV 物理行 |
| `paper_record_sample.json` | 纸面记录后端输入契约样例（待与 LabCourt 纸面模块最终样例对齐） | 导入后状态为 `candidate`，需显式确认字段 | 未确认时运行返回 `paper_field_not_confirmed` | 保存原始值、当前值、置信度、bbox 和原图摘要 |

## 行号口径

- 数据记录序号 `rows` / `peak_data_row`：从 1 开始，**不含表头**。
- CSV 物理行号 `csv_lines` / `peak_csv_line`：从 1 开始，**含表头**（表头是第 1 行，第 1 条数据是第 2 行）。
- Excel 物理位置：`worksheet` 工作表名、`header_row` 表头所在行、`worksheet_rows` / `peak_worksheet_row` 工作表物理行号、`cell_range` / `peak_cell` 单元格引用。

`peak_empty_range.csv` 与正常样例内容相同，空区间由运行参数引起。

## 对应测试

```bash
# backend 目录
python -m unittest discover -s tests -v

# 仓库根目录
python -m unittest discover -s backend/tests -t backend -v
```

样例回归见 `backend/tests/test_sample_data.py`；完整测试覆盖见 `docs/backend-b1-b7-handoff.md`。
