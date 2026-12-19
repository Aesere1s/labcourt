# Agent 只读工具

B 模块提供三个只读工具，供 Open WebUI Agent 或其他调用方使用：

- `get_verification_task(task_id)`
- `get_verification_result(task_id)`
- `explain_verification_result(task_id, question)`

对应 HTTP 入口：

```text
GET  /agent/tools/verification-task/{task_id}
GET  /agent/tools/verification-result/{task_id}
POST /agent/tools/explain-verification-result/{task_id}
```

解释工具的关键数字、状态、公式、出处、文件、列、行号和样本数均来自已保存的确定性计算结果，不在工具内自行计算。

## 只读边界

工具不能：

- 确认或修改规则
- 上传或修改数据
- 启动核验
- 修改纸面记录
- 覆盖论文报告值
- 绕过后端导出准入

每次调用会写入 `backend/logs/calls.jsonl`，记录工具名、任务 ID、问题、是否成功和错误码。
