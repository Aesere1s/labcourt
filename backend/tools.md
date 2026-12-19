# Agent 只读工具

B 模块提供三个只读工具，供 Open WebUI Agent 或其他调用方使用，接口保持稳定：

- `get_verification_task(task_id)`
- `get_verification_result(task_id)`
- `explain_verification_result(task_id, question)`

对应 HTTP 入口：

```text
GET  /agent/tools/verification-task/{task_id}
GET  /agent/tools/verification-result/{task_id}
POST /agent/tools/explain-verification-result/{task_id}
```

## 返回内容

工具的关键数字、状态、公式、出处、文件、列、行号、样本数、纸面字段、版本和导出准入均来自已保存的当前确定性 Result / Evidence，不在工具内自行计算。成功响应带 `answer_basis: "deterministic_tool_result"` 与 `read_only: true`。

- `status`：当前结果状态（`computed` / `passed` / `different` / `not_evaluable`）
- `task_status`：任务状态（包含 `suspended`）
- `result_id`、`result_version`、`is_current`
- `recomputed_value`、`reported_value`、`paper_record_value`、`difference`、`tolerance`、`peak_data_row`、`peak_csv_line`、`peak_worksheet_row`、`peak_cell`
- `source_kind`、`csv_lines`、`worksheet`、`worksheet_rows`、`header_row`、`cell_range`、`rows`、`row_range`、`sample_count`
- `paper_record`（记录 ID、字段 ID、原始值、确认值、置信度、bbox、原图摘要、字段快照与历史）
- `versions` / `previous_versions`（当前版本与已失效旧版本，旧版本仅作元数据，不返回为当前结果）
- `export_eligibility`（证据/报告导出与正式结果导出准入及阻塞原因）
- `next_action`（可能的下一步检查项）

## 区分三种结果状态

| 场景 | `verification-result` / `explain` 返回 |
|---|---|
| 从未计算 | `404 result_not_available`，消息“当前没有可引用的确定性计算结果” |
| 只有失效旧版本（规则修订、数据/纸面字段变化后未重跑） | `409 result_not_current`，`details.available_versions` 列出旧版本元数据 |
| 当前有效结果 | `200`，含当前版本、旧版本列表与导出准入 |

`verification-task` 始终返回任务上下文；无有效结果时 `current_result_available=false` 并说明原因。

## 只读边界

工具不能：

- 确认或修改规则
- 上传或修改数据
- 启动核验
- 修改纸面记录
- 覆盖论文报告值或纸面原值
- 绕过或改变导出准入

每次调用会写入 `backend/logs/calls.jsonl`，记录：时间、工具名、任务 ID、问题、是否成功、错误码、任务状态、结果状态、结果版本、结果 ID、证据 ID 和 `read_only=true`。
