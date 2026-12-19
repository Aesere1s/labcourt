# B 模块 B1–B7 后端交接与验收清单

**模块：** B 模块（Agent 与后端工具）
**仓库：** `lab-court-v2.0`（本地工作树）
**分支：** `feature/backend-agent`（基线提交 `15fa60e`，本次改动仅保留在本地工作树，未推送远端）
**日期：** 2026-12-20
**服务版本：** `paperprobe-backend-0.2.0`
**契约版本：** `paperprobe-contract-0.1`（兼容增量字段，未改变已有状态名/错误码含义）

## 1. 任务完成对照

| 分派任务 | 状态 | 主要交付 |
|---|---|---|
| B1 统一契约与来源定位 | 完成 | `rows` 恢复为不含表头数据记录序号；CSV 新增 `csv_lines`/`peak_csv_line`；Excel 新增 `worksheet`/`header_row`/`worksheet_rows`/`peak_worksheet_row`/`cell_range`/`peak_cell`；纸面记录新增 `field_id`/`bbox`/`image_sha256`；Schema、Pydantic 模型、Agent 摘要、文档、Xenon 回归同步更新 |
| B2 Excel 与结构化数据适配 | 完成 | `DatasetAdapter`（`dataset_adapter.py`）统一读取 CSV/XLSX；支持工作表选择、表头行、列类型/行数识别；`/datasets/upload` 支持 `.xlsx`；等价 CSV/Excel 得到相同峰值；`.xls` 明确不支持；提供 `backend/sample-data/peak_xlsx_normal.xlsx` |
| B3 纸面记录后端适配 | 完成（后端契约，待真实模块样例对齐） | `paper_record_routes.py` + `paper_record_service.py` + `paper_record_logic.py`；导入、字段状态机、修改/确认/挂起分离、审计历史、确认门禁、多字段选择、原图摘要/bbox/置信度、Result/Evidence 快照、Agent 只读 |
| B4 人工修正与结果版本历史 | 完成 | `task_lifecycle.py` + 版本化存储；规则修订、数据源/绑定变更、纸面字段变化触发旧 Result/Evidence `superseded`；查询/导出/Agent 只返回当前有效版本；挂起保留论文值或纸面值、恢复、任务历史审计 |
| B5 正式结构化结果导出 | 完成 | `/tasks/{task_id}/export/results.json` 与 `.csv`；仅 `passed` 且未挂起允许；`different`/`not_evaluable`/`computed`/`suspended` 只允许证据和报告；`formal-export.schema.json` |
| B6 Agent HTTP/工具适配增强 | 完成 | 三个只读工具保持路径和函数名稳定；统一来源/工作表/单元格/纸面字段/版本/导出准入/错误/下一步；无结果 `result_not_available` 与旧版本 `result_not_current` 区分；`calls.jsonl` 记录完整上下文 |
| B7 独立回归与交接 | 完成 | 54 个自动化测试、样例回归、文档/契约/README、本交接清单、仓库卫生与启动验收 |

不包含（不在 B 后端分派内）：OCR 算法、原图存储/bbox 绘制、前端工作台、Open WebUI 页面/工具注册、论文公式科学判断、真实论文案例与金标准收集、最终项目集成与封版。

## 2. 测试报告

### 2.1 测试环境

- Python 3.12.0
- FastAPI / uvicorn / Pydantic v2 / python-multipart
- `openpyxl 3.1.5`（B2 Excel 读取）
- `jsonschema 4.26.0`、`httpx`（测试用）

运行方式与结果（**实际执行，全部通过**）：

```bash
# 仓库根目录
python -m unittest discover -s backend/tests -t backend -v
# Ran 54 tests ... OK
```

```bash
# backend 目录
python -m unittest discover -s tests -v
# Ran 54 tests ... OK
```

### 2.2 测试分布

| 测试文件 | 用例数 | 覆盖 |
|---|---:|---|
| `tests/test_xenon_acceptance.py` | 5 | Xenon 正常/差异/空区间/缺列/未确认规则门禁；数据行号与 CSV 物理行号同时追踪且不混用 |
| `tests/test_api_workflow.py` | 5 | 健康检查、OpenAPI 路径与文档一致、未确认规则拒绝→确认→CSV→运行→Evidence/报告/Agent 全闭环、数据集公开字段、畸形 CSV |
| `tests/test_dataset_adapters.py` | 12 | CSV/XLSX 等价峰值、CSV 跨行字段物理行号、工作表选择与表头行、工作表行号/单元格范围、缺列/空区间/非法值、未确认规则先于读文件、损坏 Excel/缺工作表/非法表头/`.xls`、上传接口 |
| `tests/test_paper_records.py` | 7 | 导入强制 candidate、未确认禁止计算、确认后进入 Result/Evidence（原始值/当前值/置信度/bbox/原图摘要/历史）、绑定历史记录旧 task_id、修改与确认分离、旧结果失效、重新确认后新版本、字段挂起、多确认字段需显式选择、非法数值与缺失资源 |
| `tests/test_versioning.py` | 6 | 重新运行生成 v2 且旧版本 superseded、规则修订失效并需重新确认、任务数据源变更失效、禁止直接 PATCH 状态/证据指针、挂起保留论文值/纸面值、恢复、挂起期间禁止运行与正式导出 |
| `tests/test_exports.py` | 9 | 通过状态正式 JSON/CSV 导出内容与 Schema、重跑后导出当前版本、差异/不可评估/仅复算只允许证据与报告、挂起阻止正式导出、恢复后允许、失效结果不可导出、Excel 正式导出位置字段 |
| `tests/test_agent_tools.py` | 6 | 无结果 `result_not_available`、旧版本 `result_not_current` 与无结果区分、当前版本摘要/旧版本元数据/导出准入/下一步、Excel 与纸面字段摘要、挂起任务视图、只读性快照对比、调用日志字段 |
| `tests/test_sample_data.py` | 4 | 后端开发样例 CSV/XLSX 等价、差异/空区间/缺列/非法值/未确认规则、样例纸面记录 HTTP 全流程 |

### 2.3 启动验收

按 README 在仓库根目录执行 `uvicorn app.main:app --app-dir backend` 后，`GET /health` 返回 `status=ok`、`service_version=paperprobe-backend-0.2.0`。运行时目录 `backend/data`、`backend/evidence`、`backend/logs` 由服务自动创建并已加入 `.gitignore`。

## 3. 修改与新增文件清单

### 修改（相对基线 `15fa60e`）

```text
backend/README.md
backend/requirements.txt
backend/tools.md
backend/app/main.py
backend/app/api/crud_routes.py
backend/app/api/run_routes.py
backend/app/core/json_store.py
backend/app/models/__init__.py
backend/app/models/contracts.py
backend/app/services/deterministic_calculator.py
backend/app/services/local_repository.py
backend/app/services/run_export.py
backend/app/tools/verification_tools.py
backend/tests/test_xenon_acceptance.py
contracts/README.md
contracts/common.schema.json
contracts/dataset.schema.json
contracts/error.schema.json
contracts/evidence.schema.json
contracts/result.schema.json
contracts/task.schema.json
docs/backend-integration.md
```

### 新增

```text
.gitignore
backend/requirements-dev.txt
backend/app/api/paper_record_routes.py
backend/app/services/calculation_errors.py
backend/app/services/dataset_adapter.py
backend/app/services/paper_record_logic.py
backend/app/services/paper_record_service.py
backend/app/services/task_lifecycle.py
backend/sample-data/README.md
backend/sample-data/peak_normal.csv
backend/sample-data/peak_different.csv
backend/sample-data/peak_empty_range.csv
backend/sample-data/peak_missing_column.csv
backend/sample-data/peak_invalid_value.csv
backend/sample-data/peak_xlsx_normal.xlsx
backend/sample-data/peak_rule.json
backend/sample-data/paper_record_sample.json
backend/tests/__init__.py
backend/tests/helpers.py
backend/tests/test_agent_tools.py
backend/tests/test_api_workflow.py
backend/tests/test_dataset_adapters.py
backend/tests/test_exports.py
backend/tests/test_paper_records.py
backend/tests/test_sample_data.py
backend/tests/test_versioning.py
contracts/formal-export.schema.json
contracts/paper-record.schema.json
docs/backend-b1-b7-handoff.md
```

## 4. 给 A / C 的接口变更清单

### 4.1 必须适配的兼容性变更

1. **行号语义变更（B1）**
   - `rows` / `peak_data_row`：1-based 数据记录序号，不含表头。
   - CSV 物理行号改读 `csv_lines` / `peak_csv_line`（含表头）；判断基准字段 `row_number_basis`、`csv_line_number_basis`。
2. **任务状态不可直接修改（B4）**
   - `PATCH /tasks/{task_id}` 提交 `status`、`evidence_id`、`current_result_id`、`result_version`、`history` 返回 `400 invalid_request`。
   - 使用规则确认（`rule_confirmed`）、运行（`/run`）、挂起（`/suspend`）、恢复（`/resume`）驱动状态。
3. **旧结果失效（B4）**
   - 规则修订、数据源/绑定变化、纸面字段变化后，旧版本保留但 `superseded=true`；`GET /result` 返回 `409 result_not_current`，Agent 同一错误码并提供旧版本元数据；使用 `GET /tasks/{task_id}/results` 展示历史版本。
4. **导出准入拆分（B5）**
   - `export_allowed`：证据/报告导出（`computed`/`passed`/`different`/`not_evaluable` 当前证据允许，挂起时仍允许）。
   - 新增 `formal_result_export_allowed`：正式 JSON/CSV 导出，仅 `passed` 且未挂起。
   - 正式导出接口：`GET /tasks/{task_id}/export/results.json`、`GET /tasks/{task_id}/export/results.csv`。
5. **Excel 来源（B1/B2）**
   - 读取 `source_kind`、`worksheet`、`header_row`、`worksheet_rows`、`peak_worksheet_row`、`cell_range`、`peak_cell`；Excel 下 `csv_lines`/`peak_csv_line` 为 `null`。

### 4.2 新增接口

```text
POST   /tasks/{task_id}/paper-record
POST   /paper-records
GET    /paper-records
GET    /paper-records/{record_id}
GET    /paper-records/{record_id}/history
PATCH  /paper-records/{record_id}/fields/{field_id}
POST   /paper-records/{record_id}/fields/{field_id}/confirm
POST   /paper-records/{record_id}/fields/{field_id}/suspend
GET    /tasks/{task_id}/results
POST   /tasks/{task_id}/suspend
POST   /tasks/{task_id}/resume
GET    /tasks/{task_id}/export/results.json
GET    /tasks/{task_id}/export/results.csv
```

### 4.3 变更接口

- `POST /datasets/upload`：新增 `.xlsx` 支持与可选表单字段 `sheet_name`、`header_row`。
- `PATCH /tasks/{task_id}/rules/{rule_id}`：修订后触发旧结果失效并重置任务状态。
- `GET /tasks/{task_id}/result`：只返回当前有效结果；旧结果全失效时 `409 result_not_current`。
- `GET /tasks/{task_id}/export/evidence.json`、`/export/report.md`：仅当前有效证据；响应统一为错误信封（不允许时）。
- `PATCH /tasks/{task_id}`：限制可修改字段；绑定变化触发失效。
- Agent 三个只读工具的响应新增字段（保持原路径/函数名/`answer_basis`/`read_only`）：`task_status`、版本列表、统一来源、纸面快照、`export_eligibility`；无结果/旧版本错误区分。

### 4.4 新增错误码（增量）

`malformed_excel`、`worksheet_not_found`、`header_row_invalid`、`result_not_current`、`paper_record_not_found`、`paper_field_not_found`、`paper_field_not_confirmed`、`paper_field_ambiguous`、`paper_field_invalid`。

## 5. 已知限制与待联调事项

1. **纸面模块输入样例**：仓库中没有 LabCourt 纸面模块的实际接口/样例 JSON。B3 已按后端需求定义输入契约（`backend/sample-data/paper_record_sample.json`）并完成状态机与计算接入；需纸面模块提供真实样例 JSON 做一次字段映射确认。
2. **真实论文案例**：xenon 案例只验证计算与双行号；A 的真实论文规则、报告值和金标准尚未接入，B 不替 A 判断公式科学性。
3. **确定性操作范围**：仅 `peak`；其他操作作为扩展点未实现。
4. **Excel 限制**：仅 `.xlsx`；不解析公式文本，读取保存的缓存值；不支持 `.xls`。
5. **前端与 Open WebUI**：不在 B 范围；B 提供后端接口与三个只读 HTTP 工具，未做页面注册。
6. **持久化**：本地原子 JSON 存储适合单机/联调；多用户并发需替换持久化层。
7. **差异比较**：`difference` 仅比较 `reported_value`；`paper_record_value` 与复算值同存于 Result/Evidence 并可在挂起时保留，未定义第二套差异状态。

## 6. 交接使用方式

- 后端说明：`backend/README.md`
- 联调接口契约：`docs/backend-integration.md`
- Agent 工具说明：`backend/tools.md`
- 数据契约：`contracts/README.md` 与 `contracts/*.schema.json`
- 开发样例：`backend/sample-data/`
- 启动：`uvicorn app.main:app --reload --app-dir backend`
- 测试：`python -m unittest discover -s backend/tests -t backend -v`
- 运行日志：`backend/logs/runs.jsonl`、`backend/logs/calls.jsonl`（运行时生成）
- Evidence：`backend/evidence/`（运行时生成）
