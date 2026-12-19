# 队员 C 前端交付与集成状态

## 已纳入仓库

`frontend/` 包含独立工作台页面、流程交互、模拟 API、文件预览与上传预检查、响应式样式，以及工作台和 Open WebUI 之间传递任务与证据上下文的 URL 入口。

在仓库根目录启动静态页面：

```powershell
python -m http.server 5173 --directory frontend --bind 127.0.0.1
```

访问 http://127.0.0.1:5173/ 。默认的模拟数据用于演示交互，页面中的 Figure 8 积分比案例不是本仓库冻结的氙气峰值验收案例，不得把模拟数值作为真实计算结果。

## 当前集成边界

前端已有通用 HTTP 适配层，但其目标路径来自早期提案。仓库后端实际接口与之有差异，因此不能据此认定浏览器和后端已联调：

| 功能 | 前端适配器 | 仓库后端 |
|---|---|---|
| 数据集上传 | `POST /datasets` | `POST /datasets/upload` |
| 字段映射 | `POST /tasks/{id}/mapping` | `PATCH /tasks/{id}` 更新 `data_sources` |
| 任务状态 | `GET /tasks/{id}/status` | 当前没有独立状态路由 |
| 导出状态 | `GET /tasks/{id}/exports/status` | 当前没有状态路由，结果和导出使用单独接口 |
| 论文 PDF 上传 | `POST /papers` multipart | `POST /papers` 接收 JSON 元数据 |
| 用户决策、取消、重试 | 有适配器调用 | 当前后端没有对应路由 |
| 纸面图片、OCR 和字段框选 | 旧 LabCourt 记录接口 | 本仓库后端没有这些接口 |

此外，前端模拟案例是 Figure 8 双数据集积分比，仓库后端验收案例是 `waveform_495.csv` 单数据集峰值。两者的规则和状态结构不同。要开启真实模式，需要先把页面数据模型和操作流程映射到后端 `paperprobe-contract-0.1`，并围绕 `normal-01`、`different-01`、`empty-range-01` 和 `missing-column-01` 验收。

## Open WebUI

工作台能通过 URL 参数将 `task_id`、`evidence_id` 和问题带到 Open WebUI，也能生成回到工作台的链接。当前仓库未包含 Open WebUI 源码，因而没有修改或构建 Open WebUI 本体。宿主项目接入说明见 `PaperProbe-case-xenon-v2.0/evidence/open-webui-baseline.md`。
