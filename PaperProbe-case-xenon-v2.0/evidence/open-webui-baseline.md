# Open WebUI 基线与许可记录

## 仓库

- 本地仓库：`D:\日常文件\HackFlows\open-webui-agent`
- 上游项目：Open WebUI（仓库 README 指向 `open-webui/open-webui`）
- 原始工作分支：`sprint-agent`，基线提交 `8940d0c8a`；原有改动 `static/pyodide/pyodide-lock.json` 曾由 dev 启动生成，现已恢复，不包含在 PaperProbe 提交中
- PaperProbe 改造分支：`feature/paperprobe-workbench`
- PaperProbe 提交：`8539eb23a`（工作台入口与静态文件）、`193787597`（开发服务器端口链接）
- 已在本地开发服务器实际启动，Vite 使用 `http://127.0.0.1:8081/`（目标端口 8080 被占用）；原有聊天界面尚未完成模型回复验收
- 不要将 PaperProbe 改动或启动时生成文件合入 `sprint-agent` / `master`，由仓库负责人确认。

## 版本冻结待办

- [x] 记录当前基线分支/commit：`sprint-agent` / `8940d0c8a`（由团队确认是否作为最终冻结版本）
- [x] 记录 package.json 版本：`0.13.5`（开发分支标识，不替代正式发布 tag）
- [x] 记录本地启动命令：`npm run dev -- --host 127.0.0.1 --port 8080`；因端口占用实际落在 `http://127.0.0.1:8081/`
- [x] 记录本项目改动：分支 `feature/paperprobe-workbench`，提交 `8539eb23a` 和 `193787597`；独立工作台静态资产位于 `static/paperprobe/`，入口位于 `src/lib/components/layout/Sidebar.svelte`
- [ ] 将项目内新增代码的提交 cherry-pick 到本地 Open WebUI 工作树，形成可复现的一体化本地运行基线
- [ ] 许可证核对人结合 `LICENSE_HISTORY` 确认当前基线与新增文件适用条款

当前未从仓库内容确认正式版本 tag；`07b667af8-dirty` 只表示当前 HEAD 加工作树未提交修改，不应当作正式发布版本号。

## 许可提示

仓库包含 `LICENSE`、`LICENSE_NOTICE` 与 `LICENSE_HISTORY`。LICENSE_NOTICE 说明不同提交区间适用不同许可：早期提交为 MIT，中间区间为 BSD 3-Clause，后续贡献或修改适用 Open WebUI License。必须结合本项目实际基线 commit 和修改来源核对 LICENSE_HISTORY，不要把整个仓库笼统标成单一许可证。

提交/演示材料应：

- 保留适用的版权声明、许可文本和免责声明；
- 记录上游仓库链接、基线 commit/tag 和本项目改动；
- 不移除或遮挡 Open WebUI 品牌标识；
- 对新增代码记录贡献者、来源和许可证。

## 待团队填写

- 冻结基线 commit/tag：
- 实际运行版本：
- 实际启动命令：
- 新增改动 commit/diff：
- 许可证核对人和日期：
