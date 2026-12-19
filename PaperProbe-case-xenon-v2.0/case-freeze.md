# PaperProbe 氙气波形案例 v2.0

## 案例状态

- 状态：材料已固定，待确定演示区间
- 论文：First time-resolved measurement of infrared scintillation light in gaseous xenon
- 论文 DOI：10.1140/epjc/s10052-023-11618-4
- 数据集：Zenodo 7936373
- 数据文件：source/waveform_495.csv
- 数据列：dt、counts
- 数据行数：279 行（不含表头）
- dt 范围：-9 至 269
- counts 范围：0 至 1.0169659688461157
- 数据质量：空值 0，非数值 0，dt 连续递增
- 全表最大值：dt=4，counts=1.0169659688461157（CSV 第 15 行）
- 目标指标：dt=0–10 ns 区间内的 counts 峰值
- x 筛选条件：0 <= dt <= 10
- 计算公式：peak = max(counts)
- 规则状态：extracted，待用户在工作台确认后执行
- 容差：相对误差 2%（演示阈值，不作为通用科研标准）
- 金标准：区间包含 CSV 第 11–21 行，共 11 个点；峰值 dt=4 ns，counts=1.0169659688461157（CSV 第 15 行）
