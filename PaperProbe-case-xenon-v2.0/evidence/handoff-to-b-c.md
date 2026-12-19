# 交给 B/C 的案例包 v1

## 主案例

- 论文：First time-resolved measurement of infrared scintillation light in gaseous xenon
- DOI：10.1140/epjc/s10052-023-11618-4
- 数据集：Zenodo 7936373
- 数据文件：`source/waveform_495.csv`
- 目标：`dt=0–10 ns` 区间内的 `counts` 峰值
- 公式：`peak = max(counts)`
- 筛选条件：`0 <= dt <= 10`，`counts` 必须为有限数值
- 预期峰值：`dt=4 ns`，`counts=1.0169659688461157`
- 预期来源：CSV 第 11–21 行，共 11 个点；峰值在 CSV 第 15 行
- 容差：相对 2%，仅为演示阈值

## 交给 B：Agent 与后端

请实现并返回：

1. 列检查和数值检查；
2. 区间筛选；
3. `peak = max(counts)`；
4. 峰值位置、文件名、列名、CSV 行号和点数；
5. 报告值比较与 `passed` / `different` / `not_evaluable` 状态；
6. 空区间和缺列的明确错误；
7. 能写入 `evidence.json` 的统一结果结构。

## 交给 C：工作台

页面至少要能展示：

1. 论文标题和 DOI；
2. 规则公式、变量、单位和出处；
3. 用户确认规则按钮；
4. 数据文件、dt/counts 列和 0–10 ns 区间；
5. 计算结果、峰值位置、差异状态和来源行；
6. 正常、差异、空区间、缺列四种状态；
7. 不允许在规则未确认时计算。

## 四条验收案例

详见 `evidence/acceptance-cases-v1.json`。

- `normal-01`：报告值 1.0169659688461157，预期 `passed`；
- `different-01`：验收用报告值 0.8，预期 `different`；
- `empty-range-01`：区间 300–310，预期 `not_evaluable`；
- `missing-column-01`：`derived/waveform_495_missing_counts.csv` 缺少 counts 列，预期 `not_evaluable`。
