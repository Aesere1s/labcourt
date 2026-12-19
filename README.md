# PaperProbe-LabTrace

仓库包含氙气论文数据核验案例、FastAPI 后端与队员 C 的前端工作台。

## 快速启动

启动前端模拟工作台，在仓库根目录运行：

```powershell
python -m http.server 5173 --directory frontend --bind 127.0.0.1
```

打开 http://127.0.0.1:5173/ 。默认使用浏览器模拟数据，可在页面顶部切换模拟场景。模拟数据用于检查交互，不能作为论文复算结果或案例验收证据。

启动后端见 [backend/README.md](backend/README.md)。后端接口约定见 [docs/backend-integration.md](docs/backend-integration.md)。目前前端 HTTP 适配器与仓库后端的接口仍未完成契约对齐，完整工作流请使用模拟模式。接口差异和待办见 [docs/team-c-frontend.md](docs/team-c-frontend.md)。

## 仓库内容

- `PaperProbe-case-xenon-v2.0/`：冻结的氙气论文、CSV、验收案例和演示材料。
- `backend/`：论文任务、规则、CSV 峰值复算、证据和报告 API。
- `contracts/`：后端数据结构。
- `frontend/`：队员 C 的独立工作台和模拟 API。

工作台到 Open WebUI 的 URL 上下文入口已包含在前端。此仓库不包含 Open WebUI 上游源码，因此尚未在 Open WebUI 页面内安装工作台入口补丁。
