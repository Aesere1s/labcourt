# PaperProbe-LabTrace B 模块后端

这是 PaperProbe-LabTrace 的 B 模块后端，负责任务/规则/数据接口、确定性计算、纸面记录后端适配、结果版本与失效管理、证据与导出、Agent 只读工具和调用日志。B 模块不负责科研判断、OCR/bbox 绘制、前端工作台和 Open WebUI 页面改造。

## 当前完成情况（B1–B7）

- **B1 统一契约与来源定位**：`rows` / `peak_data_row` 为不含表头的 1-based 数据记录序号；CSV 另存含表头的物理行号 `csv_lines` / `peak_csv_line`；Excel 保存工作表、表头行、工作表行号、单元格范围和峰值单元格；纸面记录保存 `record_id`、`field_id`、`bbox` 和原图摘要。
- **B2 Excel 与结构化数据适配**：统一 `DatasetAdapter`，支持 `.csv` 与 `.xlsx`（`.xls` 明确不支持）；支持工作表选择、表头行、列类型/行数识别和同一套 `peak` 计算；CSV/Excel 等价输入得到相同确定性结果。
- **B3 纸面记录后端适配**：保存纸面模块记录，字段状态 `candidate → modified → confirmed` 与 `suspended`；修改和确认是两个动作；仅用户确认的数值字段能进入正式计算；保存修改前后值、操作者、时间、原因、置信度、bbox、原图摘要；Agent 只能只读查看。
- **B4 人工修正与结果版本历史**：规则修订、数据源/纸面记录绑定变化、纸面字段修改/确认/挂起都会使旧结果失效并标记 `superseded`；重新运行生成新的 Result/Evidence 版本；支持保留论文报告值或纸面值并挂起/恢复复核；旧结果不会被当作当前结果返回或导出。
- **B5 正式结构化结果导出**：新增 `GET /tasks/{task_id}/export/results.json` 与 `GET /tasks/{task_id}/export/results.csv`，仅在当前证据完整、结果为 `passed` 且任务未挂起时允许；`different`、`not_evaluable`、`computed`、`suspended` 状态只允许导出证据和报告。
- **B6 Agent HTTP/工具适配增强**：三个只读工具保持接口稳定，返回统一来源/纸面字段/版本/导出准入信息；无结果返回 `result_not_available`，只有失效旧结果时返回 `result_not_current`；调用日志写入 `calls.jsonl`。
- **B7 独立回归与交接**：测试、样例、README、契约、联调文档和交接清单已更新。

## 目录

```text
backend/
├─ app/
│  ├─ main.py
│  ├─ api/            # crud_routes / paper_record_routes / run_routes / agent_routes
│  ├─ core/           # json_store.py
│  ├─ models/         # contracts.py（Pydantic 契约）
│  ├─ services/       # calculator / dataset_adapter / paper_record_* / run_export / task_lifecycle
│  └─ tools/          # verification_tools.py（三个只读工具）
├─ sample-data/       # 后端开发样例（CSV、XLSX、规则、纸面记录）
├─ tests/             # unittest 回归（B1–B7）
├─ requirements.txt
├─ requirements-dev.txt
└─ tools.md

contracts/            # JSON Schema Draft 2020-12
docs/backend-integration.md
docs/backend-b1-b7-handoff.md
```

运行数据默认写入 `backend/data/`、`backend/evidence/`、`backend/logs/`，均为运行时生成目录，不纳入版本控制。

## 启动方式

在仓库根目录执行：

```bash
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --reload --app-dir backend
```

服务默认地址 `http://127.0.0.1:8000`：

- 健康检查：`GET /health`
- 版本信息：`GET /version`
- OpenAPI：`GET /docs`、`GET /openapi.json`

## 测试

```bash
# 安装测试依赖（httpx、jsonschema）
python -m pip install -r backend/requirements-dev.txt

# 在 backend/ 目录
python -m unittest discover -s tests -v

# 或在仓库根目录
python -m unittest discover -s backend/tests -t backend -v
```

当前共 52 个测试，覆盖 B1–B7。详细测试报告与接口变更清单见 `docs/backend-b1-b7-handoff.md`。

## 接口总览

```text
POST   /papers
GET    /papers/{paper_id}

POST   /tasks
GET    /tasks/{task_id}
PATCH  /tasks/{task_id}                       # 只能改 target/rule_id/data_sources/record_id；状态字段禁止直接改

POST   /tasks/{task_id}/extract-rule
GET    /tasks/{task_id}/rules
POST   /tasks/{task_id}/rules
GET    /tasks/{task_id}/rules/{rule_id}
PATCH  /tasks/{task_id}/rules/{rule_id}       # 修订后 version+1、清除确认、旧结果失效
POST   /tasks/{task_id}/rules/{rule_id}/confirm

POST   /tasks/{task_id}/paper-record          # 绑定纸面记录
POST   /paper-records                         # 导入纸面记录（字段一律从 candidate 开始）
GET    /paper-records
GET    /paper-records/{record_id}
GET    /paper-records/{record_id}/history
PATCH  /paper-records/{record_id}/fields/{field_id}          # 修改
POST   /paper-records/{record_id}/fields/{field_id}/confirm  # 确认
POST   /paper-records/{record_id}/fields/{field_id}/suspend  # 挂起

POST   /datasets
POST   /datasets/upload                       # .csv 或 .xlsx；Excel 可带 sheet_name、header_row 表单字段
GET    /datasets/{dataset_id}/schema

POST   /tasks/{task_id}/run
GET    /tasks/{task_id}/result                # 仅当前有效结果
GET    /tasks/{task_id}/results               # 结果版本历史（含 superseded 标记）
POST   /tasks/{task_id}/suspend               # 保留原值并挂起复核
POST   /tasks/{task_id}/resume

GET    /tasks/{task_id}/export/evidence.json
GET    /tasks/{task_id}/export/report.md
GET    /tasks/{task_id}/export/results.json   # 正式结构化导出，仅 passed 且未挂起
GET    /tasks/{task_id}/export/results.csv

GET    /agent/tools/verification-task/{task_id}
GET    /agent/tools/verification-result/{task_id}
POST   /agent/tools/explain-verification-result/{task_id}
```

## 契约与边界

- `contracts/README.md`
- `docs/backend-integration.md`
- `docs/backend-b1-b7-handoff.md`

规则未确认不能运行计算；Agent 工具默认只读；关键数字只来自已保存的确定性 Result；B 不替 A 判断论文公式正确性，不替 C 决定页面行为。
