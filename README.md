# PaperProbe-LabTrace

仓库包含氙气论文数据核验案例、FastAPI 后端与队员 C 的前端工作台。

## 快速启动

启动前端模拟工作台，在仓库根目录运行：

```powershell
python -m http.server 5173 --directory frontend --bind 127.0.0.1
```

打开 http://127.0.0.1:5173/ 。默认使用浏览器模拟数据，可在页面顶部切换模拟场景。模拟数据用于检查交互，不能作为论文复算结果或案例验收证据。

启动 PaperProbe 后端见 [backend/README.md](backend/README.md)。接口契约见 [docs/backend-integration.md](docs/backend-integration.md)。前端 HTTP 适配器已按 `paperprobe-contract-0.1` 对接后端；演示时可使用模拟模式检查交互，也可按接口说明启动真实 HTTP 工作流。

## Open WebUI 演示启动（Windows）

Open WebUI 前端与后端是两个独立进程，需要分别启动。Open WebUI 改造代码位于独立仓库 `hack-flows-s1` 的 `feature/paperprobe-workbench` 分支，不包含在本仓库中。以下命令假设 Open WebUI 仓库位于 `D:\日常文件\HackFlows\open-webui-agent`；如果目录不同，请替换为实际路径。

### 1. 准备并安装 Open WebUI 后端

安装 Python 3.11 或 3.12 和 `uv`，然后在 PowerShell 执行：

```powershell
cd "D:\日常文件\HackFlows\open-webui-agent"
uv venv --python 3.12 backend\.venv
uv pip install --python backend\.venv\Scripts\python.exe -e .
```

首次安装需要联网下载 Python 依赖，可能需要一些时间。此安装步骤只需在环境首次创建时执行。

### 2. 启动 Open WebUI 后端

在 PowerShell 窗口 A 执行：

```powershell
cd "D:\日常文件\HackFlows\open-webui-agent"
$env:HOST = "127.0.0.1"
$env:PORT = "8080"
& backend\.venv\Scripts\uvicorn.exe open_webui.main:app --host $env:HOST --port $env:PORT --ws auto
```

保持窗口 A 开启。另开一个 PowerShell 窗口检查后端：

```powershell
Invoke-WebRequest http://127.0.0.1:8080/health
```

收到 HTTP 200 后再启动前端。

### 3. 启动 Open WebUI 前端

在 PowerShell 窗口 B 执行：

```powershell
cd "D:\日常文件\HackFlows\open-webui-agent"
$env:WEBUI_BACKEND_URL = "http://127.0.0.1:8080"
npm run dev -- --port 8081
```

等待 Vite 显示本地地址，然后打开 http://127.0.0.1:8081/ 。保持窗口 A 和窗口 B 都在运行。

### 端口与故障排查

- Open WebUI 后端监听 `8080`，前端开发服务器监听 `8081`。
- PaperProbe 自身的 FastAPI 后端监听 `8000`；它负责论文核验，**不能替代 Open WebUI 后端**。
- 如果 Open WebUI 页面显示“需要后端服务”或进入 `/error`，检查窗口 A 是否还在运行，并确认 `http://127.0.0.1:8080/health` 返回 200，然后刷新页面。
- 若 `8080` 已被占用，可为 Open WebUI 后端选择其他端口；需要同时将窗口 A 的 `PORT` 和窗口 B 的 `WEBUI_BACKEND_URL` 改成同一端口。
- 若提示找不到 `uvicorn.exe` 或 `open_webui`，确认已完成依赖安装，并使用 `backend\.venv` 中的可执行文件启动；Open WebUI 要求 Python 3.11 或 3.12。
- 若 PowerShell 不允许运行 `.ps1` 激活脚本，不需要激活虚拟环境；上面的启动命令直接调用虚拟环境中的 `uvicorn.exe`。

## 仓库内容

- `PaperProbe-case-xenon-v2.0/`：冻结的氙气论文、CSV、验收案例和演示材料。
- `backend/`：论文任务、规则、CSV 峰值复算、证据和报告 API。
- `contracts/`：后端数据结构。
- `frontend/`：队员 C 的独立工作台和模拟 API。

工作台到 Open WebUI 的 URL 上下文入口已包含在前端。Open WebUI 侧栏入口和静态工作台资源维护在独立仓库 `fushik/hack-flows-s1` 的 `feature/paperprobe-workbench` 分支；该分支不是本仓库的一部分。
