# PaperProbe-LabTrace B 模块联调交接说明

**适用对象：** A（论文案例与最终集成）、C（工作台与页面交互）

**契约版本：** `paperprobe-contract-0.1`（兼容增量字段）

**服务版本：** `paperprobe-backend-0.2.0`

**当前范围：** `peak` 确定性操作；数据输入支持 UTF-8 `.csv` 与 `.xlsx`；包含纸面记录后端适配、人工修正与版本历史、正式结果导出、Agent 只读工具。B 模块不执行 OCR、不绘制 bbox、不做前端工作台、不注册 Open WebUI 页面，也不判断论文公式的科学正确性。

## 1. 启动与入口

在仓库根目录执行：

```bash
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --reload --app-dir backend
```

服务默认地址 `http://127.0.0.1:8000`，OpenAPI 为 `GET /docs` 与 `GET /openapi.json`。

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/version
```

测试依赖安装：`python -m pip install -r backend/requirements-dev.txt`；测试命令：

```bash
# 仓库根目录
python -m unittest discover -s backend/tests -t backend -v
```

## 2. 推荐调用顺序

### 2.1 CSV / Excel 主流程

```text
创建论文 → 创建任务 → 提取候选规则 → C 展示候选规则并确认
  → 上传 CSV 或 .xlsx → 读取列结构 → 把数据集引用绑定到任务
  → 运行确定性计算（生成 Result v1 + Evidence v1）
  → 查询当前 Result / 版本历史 / Evidence
  → 按 export_allowed / formal_result_export_allowed 决定导出
  → Agent 只读查询
```

### 2.2 纸面记录流程

```text
POST /paper-records（导入候选字段，一律 candidate）
  → POST /paper-records/{record_id}/fields/{field_id}/confirm（明确确认）
  → POST /tasks/{task_id}/paper-record（绑定 record_id）
  → POST /tasks/{task_id}/run（仅已确认且唯一的数值字段自动进入计算；多个已确认字段用 paper_record_field_id 指定，否则 paper_field_ambiguous）
  → Result/Evidence 的 paper_record 保存字段原始值、当前值、状态、置信度、bbox、原图摘要与历史
  → PATCH 字段修改（状态变 modified、旧结果失效）→ 重新确认 → 重新运行（Result/Evidence 新版本）
  → 或 POST /tasks/{task_id}/suspend 保留论文原值/纸面值并挂起复核
```

`extract-rule` 只创建候选规则，绝不自动确认规则。只有下面两个条件同时成立时才允许执行：

```text
rule.status == "confirmed"
rule.user_confirmed == true
```

C 不自行计算通过与否、差异百分比或导出准入，只展示后端返回的状态、错误和准入字段。

## 3. 核心契约与行号口径

### 3.1 双行号口径（B1 变更，C 必须按新口径读取）

| 字段 | 含义 |
|---|---|
| `rows` / `result.peak_data_row` | 1-based **数据记录序号**，不含表头，允许非连续 |
| `source.row_number_basis` | 固定 `one_based_data_row_excluding_header` |
| CSV：`source.csv_lines` / `result.peak_csv_line` | 1-based **CSV 物理行号**，含表头（表头第 1 行，第 1 条数据第 2 行） |
| CSV：`source.csv_line_number_basis` | 固定 `one_based_csv_line_including_header` |
| Excel：`source.worksheet` / `source.header_row` | 工作表名、表头所在工作表行（1-based） |
| Excel：`source.worksheet_rows` / `result.peak_worksheet_row` | 1-based 工作表物理行号，与 `rows` 一一对应 |
| Excel：`source.cell_range` / `result.peak_cell` | A1 单元格引用；`cell_range` 是覆盖已用数据行的 x/y 列包围范围，`peak_cell` 是峰值 y 单元格 |

`value_quality` 同时给出 `*_rows`（数据记录序号）以及对应格式的 `*_csv_lines` / `*_worksheet_rows`，错误项 `details` 中也会给出对应物理位置。

Xenon 正常案例：`rows=[10..20]`、`row_range=[10,20]`、`csv_lines=[11..21]`、`peak_data_row=14`、`peak_csv_line=15`、`point_count=11`。

### 3.2 Task 新增可选字段

```json
{
  "current_result_id": "result_xxx",
  "result_version": 1,
  "history": []
}
```

`history` 保存任务级审计事件（规则修订、绑定变化、纸面记录变化、计算、挂起/恢复）。

### 3.3 Dataset（CSV / Excel）

```json
{
  "dataset_id": "dataset_xxx",
  "filename": "sample.xlsx",
  "sha256": "…64 hex…",
  "media_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "source_kind": "excel",
  "sheet_name": "Data",
  "header_row": 1,
  "columns": [{"name": "dt", "declared_unit": null, "data_type": "number"}],
  "row_count": 5
}
```

- CSV：`source_kind="csv"`、`media_type="text/csv"`、`sheet_name=null`。
- Excel：仅支持 `.xlsx`；`source_kind="excel"`、`sheet_name` 与 `header_row` 必填（上传时未指定则解析为当前活动工作表和表头第 1 行）；`.xls` 返回 `unsupported_file_format`。
- 未声明单位时 `declared_unit=null`；声明单位与规则不一致时运行返回 `unit_mismatch`。

### 3.4 纸面记录文档（`paper-record.schema.json`）

```json
{
  "record_id": "paper_record_xxx",
  "task_id": null,
  "source": "labcourt-paper-module",
  "image_filename": "page_01.png",
  "image_sha256": "…64 hex 或 null…",
  "created_at": "2026-12-20T00:00:00Z",
  "updated_at": "2026-12-20T00:00:00Z",
  "fields": [{
    "field_id": "reported_peak",
    "label": "reported peak",
    "raw_value": "4.80",
    "current_value": "4.80",
    "unit": "counts",
    "value_type": "number",
    "status": "candidate",
    "confidence": 0.92,
    "bbox": [120, 240, 420, 280],
    "source": "ocr-candidate-sample",
    "updated_at": "2026-12-20T00:00:00Z",
    "confirmed_by": null,
    "confirmed_at": null
  }],
  "history": []
}
```

**对齐说明：** 目前仓库中未收到 LabCourt 纸面模块的实际输出样例，该输入 JSON 是 B 后端按任务要求定义的后端契约（`backend/sample-data/paper_record_sample.json`）。纸面模块提供真实样例后，只需按其字段做一次映射/对齐确认，不改变 `candidate/modified/confirmed/suspended` 状态机和确认门禁。

## 4. 论文、任务和规则接口

### 4.1 创建论文 / 任务

```http
POST /papers
Content-Type: application/json

{"title": "示例论文", "doi": "10.0000/example", "file_sha256": "aaaa…64…"}
```

```http
POST /tasks
Content-Type: application/json

{
  "paper": "paper_xxx",
  "target": {"type": "figure", "label": "Fig. 1", "description": "指定区间内的峰值"},
  "data_sources": [],
  "record_id": "paper_record_xxx"
}
```

### 4.2 提取与确认规则

```http
POST /tasks/{task_id}/extract-rule
Content-Type: application/json

{
  "formula": "peak = max(y)",
  "formula_text": "在指定区间内取 y 的最大值",
  "variables": [
    {"symbol": "x", "meaning": "自变量", "unit": "s", "source_column": "x"},
    {"symbol": "y", "meaning": "测量值", "unit": "V", "source_column": "y"}
  ],
  "conditions": ["x_min <= x <= x_max"],
  "tolerance": {"type": "relative", "value": 5, "unit": "%"},
  "paper_source": {
    "document": "示例论文", "page": 4, "section": "Results",
    "figure": "Fig. 1", "quote": "原文公式或结果摘录"
  }
}
```

响应 `201`，规则为 `status="extracted"`、`user_confirmed=false`、`version=1`。确认接口：

```http
POST /tasks/{task_id}/rules/{rule_id}/confirm

{"confirmed_by": "user"}
```

### 4.3 修改规则（B4）

```http
PATCH /tasks/{task_id}/rules/{rule_id}

{"formula_text": "新说明", "actor": "alice", "reason": "修订规则"}
```

后端会：`version + 1`；清除确认信息；规则回到 `extracted`；追加 `revision_history`；把该任务当前结果/证据标记 `superseded=true`（原因 `规则 ... 已修订为 vN`），清空当前指针，任务状态回到 `needs_rule`。之后必须重新确认再运行。

### 4.4 修改任务（B4 限制）

`PATCH /tasks/{task_id}` 仅允许修改 `target`、`rule_id`、`data_sources`、`record_id`。

- 直接提交 `status`、`evidence_id`、`current_result_id`、`result_version`、`history` 会返回 `400 invalid_request`，前端不能单独修改后端状态。
- 修改 `rule_id` / `data_sources` / `record_id` 会使旧结果失效（`task_binding_changed`），任务状态按规则确认情况回到 `rule_confirmed` 或 `needs_rule`。
- 仅修改 `target` 不影响当前结果。

## 5. 数据接口（CSV / Excel）

### 5.1 上传

```http
POST /datasets/upload
Content-Type: multipart/form-data
```

表单字段：

- `file`（必填）：`.csv` 或 `.xlsx`
- `sheet_name`（仅 Excel 可选）：指定工作表；不存在返回 `400 worksheet_not_found`（`details.available` 给出可用工作表）
- `header_row`（仅 Excel 可选，默认 1）：表头所在工作表行；非法返回 `400 header_row_invalid`

CSV 不支持 `sheet_name`，`header_row` 只能为空或 1。成功返回 `201` 与 Dataset 对象。Excel 示例：

```bash
curl -X POST http://127.0.0.1:8000/datasets/upload \
  -F "file=@sample.xlsx" -F "sheet_name=Data" -F "header_row=1"
```

解析规则：跳过完全空行；数据行序号从 1 开始（不含表头）；工作表行号保存真实物理行号；表头为空/重复或结构损坏返回 `400 malformed_excel`；非 `.xlsx` 返回 `400 unsupported_file_format`。

### 5.2 查询结构

```http
GET /datasets/{dataset_id}/schema
```

返回公共 Dataset 对象（不包含内部 `file_path`）。任务绑定：

```json
{"data_sources": [{"dataset_id": "dataset_xxx", "filename": "sample.xlsx", "sha256": "…"}]}
```

## 6. 纸面记录接口（B3）

| 方法与路径 | 作用 |
|---|---|
| `POST /paper-records` | 导入记录；字段强制从 `candidate` 开始，忽略请求中的 `status` |
| `GET /paper-records` | 列表 |
| `GET /paper-records/{record_id}` | 记录详情 |
| `GET /paper-records/{record_id}/history` | 返回 `history` 与字段快照 |
| `PATCH /paper-records/{record_id}/fields/{field_id}` | 修改字段：`{"current_value": "...", "actor": "...", "reason": "..."}` |
| `POST /paper-records/{record_id}/fields/{field_id}/confirm` | 确认字段：`{"actor": "...", "reason": "..."}` |
| `POST /paper-records/{record_id}/fields/{field_id}/suspend` | 挂起字段：`{"actor": "...", "reason": "..."}` |
| `POST /tasks/{task_id}/paper-record` | 绑定：`{"record_id": "...", "actor": "..."}` |

状态机：`candidate → modified → confirmed`，任意状态可 `suspend`；修改已确认字段会回到 `modified` 并清空确认人/时间，必须再次确认才能进入计算。每次修改/确认/挂起写入 `history`（`field_id`、`actor`、`time`、`reason`、`before`、`after`）。已绑定任务在字段变化后旧结果立即失效。

运行时的纸面值选择规则：

- 未绑定 `record_id`：不读取纸面记录。
- 已绑定：仅 `status="confirmed"` 的字段可用；数值必须有限。
  - 只有一个已确认字段：自动使用。
  - 多个已确认字段：请求体传 `paper_record_field_id`；未传返回 `409 paper_field_ambiguous`。
  - 没有已确认字段：返回 `409 paper_field_not_confirmed`。
  - 记录缺失：`404 paper_record_not_found`；字段值非数值：`409 paper_field_invalid`。
- 已绑定纸面记录时，请求体里的 `paper_record_value` 不会覆盖纸面记录确认值。

## 7. 运行、版本、失效与挂起（B4）

### 7.1 运行

```http
POST /tasks/{task_id}/run

{
  "x_min": 1, "x_max": 3, "range_unit": "s",
  "reported_value": 5,
  "paper_record_field_id": "reported_peak",
  "caller_source": "workbench"
}
```

运行成功后生成新的 `Result` 与 `Evidence`：

- 首次运行：`version=1`，`result_id=result_<hash>`，`evidence_id=evidence_<result_id>`。
- 同一任务再次运行：`version` 递增；旧 Result / Evidence 保留在磁盘并标记 `superseded=true`、`superseded_reason="rerun"`、`superseded_by=<新 ID>`；任务的 `current_result_id`、`evidence_id`、`result_version` 指向新版本。
- 任务状态随结果更新为 `computed` / `passed` / `different` / `not_evaluable`。

### 7.2 查询当前结果与历史

- `GET /tasks/{task_id}/result`：仅返回当前有效 Result。无任何结果 → `404 result_not_available`；只有已失效旧版本 → `409 result_not_current`（`details` 给出最新旧版本号、ID、失效原因）。
- `GET /tasks/{task_id}/results`：返回所有版本 `items`（带 `version`、`superseded`、`superseded_reason`、`superseded_by`）以及 `current_result_id`、`result_version`。
- `GET /tasks/{task_id}/export/evidence.json`：仅当前有效证据；旧证据不会被当作当前证据返回。

### 7.3 失效触发条件

| 触发动作 | 旧结果 | 旧证据 | 任务状态 |
|---|---|---|---|
| 重新运行（无其他修改） | `superseded`, reason `rerun` | `superseded`, 导出准入清空 | 更新为新结果状态 |
| `PATCH` 规则 | `superseded`, reason 含“规则…修订” | 失效、导出禁止 | `needs_rule` |
| `PATCH /tasks` 修改 `data_sources` / `rule_id` / `record_id` | 失效，reason 含“数据源/绑定” | 失效、导出禁止 | 规则已确认则 `rule_confirmed`，否则 `needs_rule` |
| 绑定/更换纸面记录 | 失效 | 失效、导出禁止 | 规则已确认则 `rule_confirmed`，否则 `needs_rule` |
| 纸面字段修改/确认/挂起 | 失效，reason 含“纸面字段” | 失效、导出禁止 | 规则已确认则 `rule_confirmed`，否则 `needs_rule` |

### 7.4 挂起与恢复

```http
POST /tasks/{task_id}/suspend
{"actor": "alice", "reason": "保留论文原值等待复核", "retained_field": "reported_value"}
```

- `retained_field` 可取 `reported_value`、`paper_record_value`、`none`（也接受别名 `keep_original: "reported" | "paper_record"`）；省略时优先保留 `reported_value`，其次 `paper_record_value`。当前结果没有对应值时返回 `400 invalid_request`。
- 任务状态变为 `suspended`；Evidence 写入 `suspended=true` 与 `suspension={actor,time,reason,retained_field,retained_value}`；旧值不会被复算值覆盖；`formal_result_export_allowed=false`，但证据/报告仍可导出。
- 挂起期间 `/run` 返回 `409 task_not_ready`；重复挂起返回 `409 task_state_conflict`。
- `POST /tasks/{task_id}/resume`（`{"actor","reason"}`）：任务状态恢复到当前结果状态，清除 `suspension`，按结果状态重新计算正式导出准入（仅 `passed` 恢复允许）。

## 8. 导出（B5）

| 接口 | 允许条件 | 不允许时 |
|---|---|---|
| `GET /tasks/{task_id}/export/evidence.json` | 当前证据 `export_allowed=true`（`computed`/`passed`/`different`/`not_evaluable` 均允许；挂起时仍允许） | `409 export_not_allowed`；只有旧证据时 `409 export_not_allowed`（`details.reason=only_superseded_evidence`）；无证据 `409 evidence_incomplete` |
| `GET /tasks/{task_id}/export/report.md` | 同上 | 同上 |
| `GET /tasks/{task_id}/export/results.json` | `formal_result_export_allowed=true`：当前证据完整、`status="passed"`、任务未挂起 | `409 export_not_allowed`（不同状态给出原因）；失效无当前结果 `409 result_not_current`；无结果 `404 result_not_available` |
| `GET /tasks/{task_id}/export/results.csv` | 同上；单行汇总 CSV | 同上 |

正式导出内容携带：完整任务、规则、数据集（移除内部 `file_path`）、当前 Result、当前 Evidence、`source`、`versions`（`contract_version`、`rule_version`、`result_version`、`calculator_version`、`evidence_schema_version`）和 `exported_at`。JSON 结构见 `contracts/formal-export.schema.json`；CSV 列见 `backend/app/services/run_export.py` 的 `FORMAL_CSV_COLUMNS`。

差异定义保持不变：

```text
absolute = abs(recomputed - reported)
relative_pct = absolute / abs(reported) * 100
```

`reported_value == 0` 时相对差异不可定义；若规则为绝对容差则按绝对容差判断。

## 9. Agent 只读工具（B6）

```text
GET  /agent/tools/verification-task/{task_id}
GET  /agent/tools/verification-result/{task_id}
POST /agent/tools/explain-verification-result/{task_id}
```

解释请求 `{"question": "为什么复算值和论文报告值不同？"}`。响应要点：

- `answer_basis: "deterministic_tool_result"`、`read_only: true`
- `status`（结果状态）与 `task_status`（任务状态，含 `suspended`）
- `result_id`、`result_version`、`is_current`、`versions`、`previous_versions`
- 报告值、纸面记录值、复算值、峰值位置（数据行/CSV 行/工作表行/单元格）、差异、容差、公式、论文出处、数据文件、列、行号范围、样本数、错误项
- 统一来源：`source_kind`、`csv_lines`、`worksheet`、`worksheet_rows`、`header_row`、`cell_range`
- `paper_record`：记录 ID、字段 ID、原始值、确认值、置信度、bbox、原图摘要、字段快照与历史
- `export_eligibility`：`evidence_export_allowed`、`formal_result_export_allowed` 及阻塞原因、`suspended`
- `next_action`：下一步建议（挂起时提示先恢复/复核）

三种状态严格区分：

| 场景 | `verification-result` / `explain` |
|---|---|
| 从未计算 | `404 result_not_available`，“当前没有可引用的确定性计算结果” |
| 只有失效旧版本 | `409 result_not_current`，`details.available_versions` 给出旧版本元数据；不返回旧数字作为当前值 |
| 当前有效结果 | `200`，含当前版本和旧版本元数据 |

`verification-task` 始终返回任务上下文；无有效结果时 `current_result_available=false` 并说明原因。

## 10. 状态与错误码

### 10.1 结果状态

| 状态 | 含义 |
|---|---|
| `computed` | 已完成复算，但没有论文报告值可比较；仅证据/报告可导出 |
| `passed` | 复算值在确认容差内；且未挂起时允许正式结果导出 |
| `different` | 复算值超出确认容差；仅证据/报告可导出 |
| `not_evaluable` | 有阻塞错误，当前不能可靠给出复算结论；仅证据/报告可导出 |
| `needs_context` | 规则缺少执行所需上下文 |

任务状态：`created`、`needs_rule`、`rule_confirmed`、`ready_to_run`、`running`、`computed`、`passed`、`different`、`not_evaluable`、`suspended`。

纸面字段状态：`candidate`、`modified`、`confirmed`、`suspended`。

### 10.2 错误码（新增项用 ★ 标注）

| 错误码 | 典型 HTTP | 说明 |
|---|---:|---|
| `invalid_request` | 400 | 请求字段非法（含尝试 PATCH 任务状态、错误 retained_field 等） |
| `resource_not_found` | 404 | 论文/任务/etc 不存在 |
| `task_state_conflict` | 409 | 重复挂起或对非挂起任务 resume |
| `rule_not_found` / `rule_not_confirmed` / `rule_needs_context` / `invalid_rule` | 404/409 | 规则相关 |
| `task_not_ready` | 409 | 任务未绑定规则/数据集，或处于 `suspended` |
| `dataset_not_found` / `file_not_found` | 404 | 数据集/文件缺失 |
| `unsupported_file_format` | 400 | 非 `.csv` / `.xlsx` |
| `malformed_csv` / `malformed_excel`★ | 400 | 文件结构无法解析 |
| `worksheet_not_found`★ / `header_row_invalid`★ | 400 | Excel 工作表/表头行错误 |
| `missing_column` | Result 内错误项 / 409 | 缺列；`details.columns`、`details.headers` |
| `non_numeric_value` / `no_finite_values` | Result 内错误项 | 选区内非法/NaN/Inf 值，含数据行与物理位置 |
| `empty_range` | Result 内错误项 | 筛选区间无数据点 |
| `invalid_range` / `unit_missing` / `unit_mismatch` / `reported_value_invalid` | 400/409 | 区间、单位、报告值错误 |
| `relative_difference_undefined` | Result 内错误项 | 报告值为 0 且使用相对容差 |
| `unsupported_operation` | 409 | 非 `peak` |
| `evidence_incomplete` | 409 | 无可导出证据 |
| `result_not_available` | 404 | 从未产生结果 |
| `result_not_current`★ | 409 | 只有失效旧结果，当前无有效结果 |
| `export_not_allowed` | 409 | 后端状态不允许该导出 |
| `paper_record_not_found`★ / `paper_field_not_found`★ | 404 | 纸面记录/字段缺失 |
| `paper_field_not_confirmed`★ / `paper_field_ambiguous`★ / `paper_field_invalid`★ | 409/400/409 | 纸面字段未确认、多个已确认未指定、值非数值 |
| `agent_write_forbidden` / `internal_error` | — | 保留 |

统一错误体：`{"error": {"code", "message", "details", "blocking", "retryable", "task_id", "rule_id", "dataset_id", "fields"}}`（见 `contracts/error.schema.json`）。

## 11. 日志

- 确定性运行日志：`backend/logs/runs.jsonl`。记录时间、事件、调用来源、任务/规则/数据集/证据 ID、请求参数、规则版本、结果版本、计算器版本、状态、结果摘要（含 `result_id`、`result_version`）和错误原因。
- Agent 工具调用日志：`backend/logs/calls.jsonl`。记录时间、工具名、任务 ID、问题、成功状态、错误码、任务状态、结果状态、结果版本、结果 ID、证据 ID 和 `read_only=true`。

日志目录为运行时生成，不提交到仓库。

## 12. 交接边界

### A 负责提供

真实论文元数据与文件摘要、公式原文/变量/单位/条件、论文出处、确认后的 Rule、论文报告值与金标准、最终集成。B 不判断公式科学正确性。

### C 负责接入

按上述 API 驱动工作台；展示候选规则并触发确认；展示后端状态、错误、双行号/工作表位置、样本数和导出准入；用 `export_allowed` 控制证据/报告入口、用 `formal_result_export_allowed` 控制正式结果入口；透传 `record_id` 与 `paper_record_field_id`；不读取 B 内部 Python 模块、不自行计算。

### 给 C/A 的兼容性提醒（B1–B6 变更）

1. **`rows` 含义变更**：由“含表头 CSV 物理行”改为“不含表头数据记录序号”；CSV 物理行请读取 `csv_lines` / `peak_csv_line`。
2. **任务状态不可直接 PATCH**：`PATCH /tasks/{task_id}` 不再接受 `status`、`evidence_id`；请通过确认、运行、挂起、恢复接口驱动状态。
3. **规则修订/数据变更/纸面字段变化**会使旧结果失效：当前结果接口可能返回 `409 result_not_current`，旧版本在 `/tasks/{task_id}/results` 中可审计但不可当当前结果。
4. **`not_evaluable` 证据/报告允许导出**（B5）：证据导出准入字段仍为 `export_allowed`，正式结果准入新增 `formal_result_export_allowed`。
5. **Excel 来源**：读取 `worksheet`、`worksheet_rows`、`peak_worksheet_row`、`cell_range`、`peak_cell`、`header_row`，不要读取 `csv_lines`。

## 13. 已知限制

- 确定性操作只实现 `peak`；平均值、标准差、积分、斜率、变量代入和两曲线比较是后续扩展点。
- Excel 仅支持 `.xlsx`，不支持 `.xls`、加密工作簿或跨工作簿引用；不解析 Excel 公式文本，依赖文件保存的缓存值。
- 纸面记录后端按本文档定义的后端契约实现，等待 LabCourt 纸面模块真实输出样例做最终字段对齐；不包含 OCR、图片存储或 bbox 绘制。
- 本地 JSON 持久化适合单机/联调；多用户并发部署需替换持久化层，不改变契约和计算核心。
- Agent 工具只做确定性数据投影与只读解释，不调用大模型生成自然语言数值。
- 未实现 Open WebUI 页面/工具注册、前端工作台、路演或最终封版。

## 14. 验收状态

当前自动化回归共 52 个测试全部通过，覆盖：

- Xenon 四案例（正常、差异、空区间、缺列）与未确认规则门禁、双行号同时追踪
- CSV/Excel 等价复算、工作表选择、表头行、Excel 异常路径与上传接口
- 纸面记录导入/确认门禁/修改/挂起/多字段选择/审计历史/原图摘要与 bbox
- 重新运行版本递增、旧版本失效、规则修订/数据绑定/纸面字段变化失效
- 挂起保留论文值/纸面值、恢复、导出准入切换
- 正式 JSON/CSV 导出与证据/报告导出准入
- Agent 三个只读工具的有结果/无结果/旧版本/Excel/纸面/挂起场景、调用日志和只读性
- 后端开发样例（CSV、XLSX、纸面记录 JSON）

详细列表与测试输出见 `docs/backend-b1-b7-handoff.md`。
