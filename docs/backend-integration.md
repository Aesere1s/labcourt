# PaperProbe-LabTrace B 模块联调交接说明

**适用对象：** A（论文案例与最终集成）、C（工作台与页面交互）

**契约版本：** `paperprobe-contract-0.1`

**服务版本：** `paperprobe-backend-0.1.0`

**首版范围：** CSV 数据源 + `peak` 操作。`peak` 的定义是在闭区间 `x_min <= x <= x_max` 内计算规则映射目标列的最大值。规则变量可以使用通用 `x/y`，也可以使用案例中的 `dt/counts`。结果中的 CSV 行号按文件物理行号计数，表头为第 1 行。

## 1. 启动与入口

在项目根目录执行：

```bash
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --reload --app-dir backend
```

服务默认地址为 `http://127.0.0.1:8000`。OpenAPI 页面：

```text
GET /docs
GET /openapi.json
```

健康和版本检查：

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/version
```

## 2. 推荐调用顺序

```text
创建论文
  -> 创建任务
  -> 提取候选规则
  -> C 展示候选规则，用户确认
  -> 上传 CSV
  -> 把数据集引用绑定到任务
  -> 运行确定性计算
  -> 查询 Result / Evidence
  -> 按 export_allowed 决定是否提供导出
  -> Agent 读取已保存结果
```

`extract-rule` 只创建候选规则，绝不会自动确认规则。只有下面两个条件同时满足时才允许执行：

```text
rule.status == "confirmed"
rule.user_confirmed == true
```

C 不需要也不应自行计算通过与否、差异百分比或导出准入，只展示后端返回的状态和错误。

## 3. 论文、任务和规则接口

### 3.1 创建论文

```http
POST /papers
Content-Type: application/json
```

请求：

```json
{
  "title": "示例论文",
  "doi": "10.0000/example",
  "file_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}
```

`paper_id` 可以省略，后端会生成。响应状态为 `201`，返回论文对象。

### 3.2 创建任务

```http
POST /tasks
Content-Type: application/json
```

推荐用已创建论文的 ID：

```json
{
  "paper": "paper_xxx",
  "target": {
    "type": "figure",
    "label": "Fig. 1",
    "description": "指定区间内的峰值"
  },
  "data_sources": [],
  "record_id": "paper-record-001"
}
```

`paper` 也可以直接传完整论文对象。`task_id`、`created_at` 和 `updated_at` 可以省略，由后端生成。任务初始状态为 `created`。

### 3.3 提取候选规则

```http
POST /tasks/{task_id}/extract-rule
Content-Type: application/json
```

请求：

```json
{
  "formula": "peak = max(y)",
  "formula_text": "在指定区间内取 y 的最大值",
  "variables": [
    {
      "symbol": "x",
      "meaning": "自变量",
      "unit": "s",
      "source_column": "x"
    },
    {
      "symbol": "y",
      "meaning": "测量值",
      "unit": "V",
      "source_column": "y"
    }
  ],
  "conditions": ["x_min <= x <= x_max"],
  "tolerance": {
    "type": "relative",
    "value": 5,
    "unit": "%"
  },
  "paper_source": {
    "document": "示例论文",
    "page": 4,
    "section": "Results",
    "figure": "Fig. 1",
    "quote": "原文公式或结果摘录"
  }
}
```

响应状态为 `201`。响应中的规则必须是：

```json
{
  "status": "extracted",
  "user_confirmed": false,
  "confirmed_by": null,
  "confirmed_at": null,
  "version": 1
}
```

论文公式、变量、单位和适用条件由 A 负责科学确认，B 只执行已确认规则。

### 3.4 确认规则

```http
POST /tasks/{task_id}/rules/{rule_id}/confirm
Content-Type: application/json
```

请求可以为空，也可以带确认人：

```json
{
  "confirmed_by": "user"
}
```

确认成功返回 `200`，规则变为 `confirmed`，任务变为 `rule_confirmed`。

### 3.5 修改已确认规则

```http
PATCH /tasks/{task_id}/rules/{rule_id}
Content-Type: application/json
```

修改后后端会：

- `version + 1`
- 清除 `user_confirmed`、`confirmed_by`、`confirmed_at`
- 将状态改回 `extracted`
- 追加 `revision_history`
- 要求用户重新确认

因此 C 在修改规则后应重新显示确认门禁。

## 4. CSV 数据接口

### 4.1 上传 CSV

```http
POST /datasets/upload
Content-Type: multipart/form-data
```

表单字段名必须是 `file`。首版要求文件名以 `.csv` 结尾，文本编码使用 UTF-8 或 UTF-8 BOM。上传成功返回 `201`，后端计算文件 SHA-256 并识别列结构：

```json
{
  "dataset_id": "dataset_xxx",
  "filename": "example.csv",
  "sha256": "...64 位十六进制摘要...",
  "media_type": "text/csv",
  "columns": [
    {"name": "x", "declared_unit": null, "data_type": "number"},
    {"name": "y", "declared_unit": null, "data_type": "number"}
  ],
  "row_count": 5,
  "source_kind": "csv"
}
```

### 4.2 查询数据集结构

```http
GET /datasets/{dataset_id}/schema
```

返回 Dataset 对象。任务引用必须保留 `dataset_id`、`filename` 和 `sha256`：

```json
{
  "data_sources": [
    {
      "dataset_id": "dataset_xxx",
      "filename": "example.csv",
      "sha256": "...64 位十六进制摘要..."
    }
  ]
}
```

通过 `PATCH /tasks/{task_id}` 写入 `data_sources` 后，任务可以进入运行流程。

## 5. 确定性运行与结果

### 5.1 运行任务

```http
POST /tasks/{task_id}/run
Content-Type: application/json
```

请求：

```json
{
  "x_min": 1,
  "x_max": 3,
  "range_unit": "s",
  "reported_value": 5,
  "paper_record_value": 5,
  "caller_source": "workbench"
}
```

`reported_value` 和 `paper_record_value` 可以为空。没有论文报告值时，结果只能是 `computed`，不能标记为 `passed`。

成功形成 Result 时 HTTP 状态为 `200`，即使结果状态是 `not_evaluable`，也会返回结构化 Result 和错误项。任务上下文、规则或数据集缺失，以及缺列等无法形成可靠 Result 的阻塞情况返回 `409`。

### 5.2 Result 关键字段

```json
{
  "status": "passed",
  "operation": "peak",
  "range": {
    "column": "x",
    "x_min": 1.0,
    "x_max": 3.0,
    "unit": "s",
    "boundary": "closed"
  },
  "result": {
    "peak_x": 3.0,
    "peak_y": 5.0,
    "unit": "V"
  },
  "reported_value": 5.0,
  "comparison_status": "passed",
  "difference": {
    "absolute": 0.0,
    "relative_pct": 0.0,
    "relative_difference_undefined": false,
    "tolerance": {
      "type": "relative",
      "value": 5.0,
      "unit": "%"
    }
  },
  "source": {
    "file": "example.csv",
    "x_column": "x",
    "y_column": "y",
    "rows": [2, 3, 4],
    "row_range": [2, 4],
    "point_count": 3,
    "row_number_basis": "one_based_csv_line_including_header"
  }
}
```

`rows` 是实际使用的 CSV 文件行号，按 1 开始并包含表头行，允许非连续。`row_range` 只是摘要，不能替代 `rows`。本仓库 xenon 验收因此返回 `[11, 21]`，峰值所在 CSV 行为 `15`。

差异定义：

```text
absolute = abs(recomputed - reported)
relative_pct = absolute / abs(reported) * 100
```

当 `reported_value == 0` 时，相对差异不可定义，后端不会生成虚假的百分比；如果规则使用绝对容差，仍可以按绝对容差判断。

## 6. 状态和错误处理

### 6.1 结果状态

| 状态 | 含义 |
|---|---|
| `computed` | 已完成复算，但没有论文报告值可比较 |
| `passed` | 复算值在确认的容差内 |
| `different` | 复算值超出确认的容差 |
| `not_evaluable` | 有阻塞错误，当前不能可靠给出复算结论 |
| `needs_context` | 规则缺少执行所需的上下文 |

### 6.2 常见错误码

| 错误码 | 典型 HTTP | 处理建议 |
|---|---:|---|
| `task_not_ready` | 409 | 先确认规则并准备任务 |
| `rule_not_confirmed` | 409 | 规则仍未满足确认门禁 |
| `rule_needs_context` | 409 | 补齐公式、变量、单位、映射或出处 |
| `dataset_not_found` | 404/409 | 检查任务中的数据集引用 |
| `missing_column` | 409 | 检查规则 `source_column` 与 CSV 表头 |
| `empty_range` | Result 中错误项 | 调整区间或补充数据 |
| `non_numeric_value` | Result 中错误项 | 修正选区内目标列的非法值 |
| `no_finite_values` | Result 中错误项 | 处理 NaN 或 Inf |
| `unit_mismatch` | 409 | 统一区间、规则和数据列单位 |
| `malformed_csv` | 400 | 修正 CSV 表头、列数或编码 |
| `unsupported_file_format` | 400/409 | 首版只接收 CSV |

统一错误体形状：

```json
{
  "error": {
    "code": "missing_column",
    "message": "CSV 缺少规则映射列",
    "details": {"columns": ["y"]},
    "blocking": true,
    "retryable": true,
    "task_id": "task_xxx",
    "rule_id": "rule_xxx",
    "dataset_id": "dataset_xxx",
    "fields": ["dataset.columns.y"]
  }
}
```

## 7. Evidence 和报告导出

```http
GET /tasks/{task_id}/export/evidence.json
GET /tasks/{task_id}/export/report.md
```

导出是否允许由后端 `Evidence.export_allowed` 决定。

通常以下状态允许导出：

```text
computed / passed / different
```

以下情况会返回 `409` 并给出 `export_not_allowed` 或 `evidence_incomplete`：

- 计算存在阻塞错误
- 规则未确认
- 证据尚未形成
- 结果不能复核

Evidence 至少包含论文信息、规则公式和出处、用户确认信息、数据文件和 SHA-256、实际行号、样本数、报告值、复算值、差异、容差、处理历史、版本和导出准入。

## 8. Agent 只读工具

HTTP 入口：

```text
GET  /agent/tools/verification-task/{task_id}
GET  /agent/tools/verification-result/{task_id}
POST /agent/tools/explain-verification-result/{task_id}
```

解释工具请求：

```json
{
  "question": "为什么复算值和论文报告值不同？"
}
```

成功响应包含：

- `answer_basis: "deterministic_tool_result"`
- 任务状态
- 报告值和复算值
- 差异和容差
- 公式和论文出处
- 数据文件、列、行号和样本数
- 下一步检查建议
- `read_only: true`

Agent 工具不能确认规则、修改规则、上传或修改数据、启动核验、修改纸面记录、覆盖论文值或绕过导出准入。没有已保存 Result 时，工具返回 `result_not_available`，不能自行推算数字。

## 9. 日志

确定性运行日志：

```text
backend/logs/runs.jsonl
```

至少记录：时间、调用来源、任务、规则、数据集、证据 ID、请求参数、规则版本、计算器版本、状态、结果摘要和错误原因。

Agent 工具调用日志：

```text
backend/logs/calls.jsonl
```

至少记录：时间、工具名、任务 ID、问题、成功状态、错误码和 `read_only`。

## 10. A/C 交接边界

### A 负责提供

- 真实论文元数据和文件摘要
- 论文公式原文、变量、单位和适用条件
- 论文出处
- 用户确认后的 Rule
- 论文报告值和金标准结果
- 最终项目集成

替换真实案例时只需替换 Paper、Rule、Dataset、报告值和预期结果，不改变 `DeterministicCalculator` 的接口结构。

### C 负责接入

- 按上述 API 顺序驱动工作台
- 展示规则候选并触发确认动作
- 展示后端状态、错误、行号、样本数和导出准入
- 将 `export_allowed` 作为按钮或导出入口的唯一准入依据
- 透传 `record_id` 关联纸面记录

C 不读取 B 的内部 Python 模块，不自行计算峰值、差异或任务状态。

## 11. 已知限制

- 首版只支持 UTF-8 CSV，不包含 Excel、PDF OCR 或纸面记录自动识别。
- 首版只支持 `operation=peak`，平均值、标准差、积分、斜率和公式变量代入属于后续扩展。
- 纸面记录当前只保存 `record_id`，不实现 OCR、bbox 或人工修正流程。
- 规则的科学正确性、论文案例选择和金标准由 A 负责，B 不自动判断论文是否正确或是否存在造假。
- 本地 JSON 持久化适合首版单机和联调；最终集成如需多用户并发，应替换持久化层，不改变契约和计算核心。

## 12. 验收状态

### Xenon 案例验收

在仓库根目录运行：

```bash
PYTHONPATH=backend python -m unittest discover -s backend/tests -v
```

测试由 `PaperProbe-case-xenon-v2.0/evidence/acceptance-cases-v1.json` 驱动，覆盖 `normal-01`、`different-01`、`empty-range-01`、`missing-column-01`，并验证未确认规则门禁。正常案例的 `result` 同时包含通用字段 `peak_x`、`peak_y` 和案例字段 `peak_dt`、`peak_csv_row`；数据来源行号采用包含表头的 CSV 物理行号。

第 10 阶段 API 级验收已完成，已覆盖：

- 正常值：`passed`
- 超容差：`different`
- 空区间：`not_evaluable + empty_range`
- 缺列：`missing_column`
- 非法值：`not_evaluable + non_numeric_value`
- 未确认规则门禁
- 已确认规则版本化修订
- Evidence 和 Markdown 导出准入
- 三个 Agent 只读工具
- `runs.jsonl` 和 `calls.jsonl`

最终验收运行无 Pydantic 序列化警告。当前待做事项是使用 A 的真实论文案例和 C 的工作台完成联调，不扩展首版计算范围。
