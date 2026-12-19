# PaperProbe-LabTrace 数据契约

本目录保存 B 模块与 A、C 之间共享的数据契约，格式为 JSON Schema Draft 2020-12。字段语义、状态门禁、错误码和边界约定以 `docs/backend-integration.md` 为准。

## 契约文件

- `common.schema.json`：公共 ID、时间、状态、变量、容差、出处、修订事件、纸面记录字段/快照、挂起信息
- `task.schema.json`：论文核验任务；新增可选 `current_result_id`、`result_version`、`history`
- `rule.schema.json`：候选或已确认的论文核验规则
- `dataset.schema.json`：CSV 或 `.xlsx` 结构化数据源（`source_kind`、`media_type`、`sheet_name`、`header_row`）
- `paper-record.schema.json`：后端保存的纸面记录文档（字段状态、置信度、bbox、原图摘要、审计历史）
- `result.schema.json`：确定性计算结果；含数据行号/物理来源、纸面快照、版本和失效标记
- `evidence.schema.json`：证据包；含来源、纸面快照、版本、失效标记、证据/正式结果导出准入和挂起信息
- `formal-export.schema.json`：正式结构化结果导出（JSON）的包装结构
- `error.schema.json`：统一错误响应和错误码

## 版本

- 契约版本：`paperprobe-contract-0.1`（兼容增量字段；未改变已有状态名和错误码含义）
- 服务版本：`paperprobe-backend-0.2.0`
- 证据 Schema 版本：`paperprobe-evidence-0.2`
- 计算器版本：`paperprobe-calc-0.2`
- 正式导出 Schema 版本：`paperprobe-formal-export-0.1`
- 首版数据输入：UTF-8 `.csv` 与 `.xlsx`（不支持 `.xls`）
- 首版确定性操作：`peak`

## 关键约束

- `rule.status = "confirmed"` 和 `user_confirmed = true` 必须同时成立，否则 `/run` 返回 `rule_not_confirmed`。
- 已确认规则不能原位修改；`PATCH` 规则形成新版本、清除确认，并使旧结果失效。
- 任务状态、结果指针、证据指针只能由后端动作维护，`PATCH /tasks/{task_id}` 不能直接修改 `status`、`evidence_id`、`current_result_id`、`result_version`、`history`。
- **双行号口径**：
  - `rows` / `peak_data_row`：1-based **数据记录序号**，不含表头，允许非连续。
  - CSV：`csv_lines` / `peak_csv_line` 为 1-based **物理文件行号**，含表头（表头为第 1 行）；`csv_line_number_basis = "one_based_csv_line_including_header"`。
  - Excel：`worksheet` 工作表名、`header_row` 表头所在工作表行、`worksheet_rows` / `peak_worksheet_row` 1-based 工作表物理行号、`cell_range` / `peak_cell` 为 A1 单元格引用（`cell_range` 为覆盖已用数据行的 x/y 列包围范围，精确使用行以 `worksheet_rows` 为准）。
- 首版 x 区间使用闭区间 `x_min <= x <= x_max`。
- 没有论文报告值时结果为 `computed`，不能标记为 `passed`。
- 论文报告值为 0 时相对差异不可定义，不能返回假百分比。
- 纸面记录字段导入后一律为 `candidate`；只有 `confirmed` 的数值字段能进入正式计算；修改后重新变为 `modified`，必须再次确认。
- 结果/证据版本：重新运行生成新版本，旧版本保留在磁盘并标记 `superseded=true`，当前接口只返回当前版本。
- 导出准入由后端决定：
  - `export_allowed`：证据和 Markdown 报告导出（`computed` / `passed` / `different` / `not_evaluable` 的当前证据允许）。
  - `formal_result_export_allowed`：正式 JSON/CSV 结果导出，仅 `passed` 且任务未挂起时允许。
- Agent 工具只读，不能确认规则、上传或修改数据、启动核验、修改纸面记录或绕过导出准入。

这些 Schema 只定义数据形状，不实现任务状态机、计算、持久化或 HTTP 路由。
