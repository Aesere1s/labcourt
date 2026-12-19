# PaperProbe-LabTrace B 模块后端

这是 PaperProbe-LabTrace 的 B 模块后端，负责 Agent 工具、确定性计算、后端接口、证据结构和调用日志。

## 当前完成情况

B 模块已经完成首版独立后端闭环的实现部分：

- FastAPI 应用入口和 OpenAPI
- 任务、规则、论文和数据集接口
- 本地原子 JSON 持久化
- 规则确认门禁和版本化修订
- CSV + `peak` 确定性计算
- 结果、证据和 Markdown 报告
- 运行日志和 Agent 工具调用日志
- Agent 三个只读工具
- 独立正常、差异、空区间、缺列和非法数据样例

内部职责和文件交接见：

- `backend/模块协同记录.md`

## 目录

```text
backend/
├─ app/
│  ├─ main.py
│  ├─ api/
│  ├─ core/
│  ├─ models/
│  ├─ services/
│  └─ tools/
├─ data/
├─ evidence/
├─ logs/
├─ sample-data/
├─ tests/
├─ requirements.txt
├─ tools.md
└─ 模块协同记录.md
```

## 启动方式

在项目根目录执行：

```bash
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --reload --app-dir backend
```

服务启动后：

- 健康检查：`GET /health`
- 版本信息：`GET /version`
- OpenAPI：`GET /docs`
- Agent 任务查询：`GET /agent/tools/verification-task/{task_id}`
- Agent 结果查询：`GET /agent/tools/verification-result/{task_id}`
- Agent 结果解释：`POST /agent/tools/explain-verification-result/{task_id}`

## 契约边界

后端实现必须遵守：

- `contracts/README.md`
- `docs/backend-integration.md`

规则未确认时不能执行计算；Agent 工具默认只读；关键数字必须来自确定性程序。
