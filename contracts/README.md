# PaperProbe-LabTrace 数据契约

本目录保存 B 模块与 A、C 之间共享的数据契约，格式为 JSON Schema Draft 2020-12。

## 契约来源

字段语义、状态门禁、错误码和边界约定冻结于：

- `docs/backend-integration.md`

本阶段已生成：

- `common.schema.json`：公共 ID、时间、状态、变量、容差、出处和版本定义
- `task.schema.json`：论文核验任务
- `rule.schema.json`：候选或已确认的论文核验规则
- `dataset.schema.json`：首版 CSV 数据源
- `result.schema.json`：确定性计算结果
- `evidence.schema.json`：可追溯证据包
- `error.schema.json`：统一错误响应和错误码

## 版本

- 契约版本：`paperprobe-contract-0.1`
- Schema 规范：JSON Schema Draft 2020-12
- 首版数据输入：CSV
- 首版确定性操作：`peak`

## 关键约束

- `rule.status = "confirmed"` 和 `user_confirmed = true` 必须同时成立。
- 已确认规则不能原位修改；修改必须形成新版本并重新确认。
- `extract-rule` 只能产生候选规则，不能直接确认或启动计算。
- 结果行号使用 1-based 数据记录序号，不包含 CSV 表头；实际非连续行保存在 `rows`。
- 首版 x 区间使用闭区间 `x_min <= x <= x_max`。
- 没有论文报告值时结果为 `computed`，不能标记为 `passed`。
- 论文报告值为 0 时相对差异不可定义，不能返回假百分比。
- Agent 工具只读，不能通过工具确认规则、上传或修改数据、启动核验或绕过导出准入。

这些 Schema 只定义数据形状，不实现任务状态机、计算、持久化或 HTTP 路由。