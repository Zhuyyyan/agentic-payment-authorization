# 从输出定位到决策

[正式运行摘要](../evidence/execution/README.md) · [估计方法](experiment-design.md) · [复算命令](reproduce.md)

正式输入为 Synthetic Data。校准和测试互相隔离。测试的 211,968 笔合法订单与 88,032 笔未经授权订单被重复用于六种策略、两个目标。分母按各自种子块计算，表中报告块均值。CSV 的比率是小数，展示百分比或百分点时乘 100，ELP 保持原单位。

## 数据路径

|问题|文件和字段|实现与对应展示|
|---|---|---|
|阈值如何产生|[逐块网格](../published/calibration/per_seed_grid.csv) → [均值](../published/calibration/mean_grid.csv) → [锁定点](../published/calibration/selected_thresholds.csv)，按 policy、threshold、target 追踪|Experiment.calibrate 与 choose_threshold，表3|
|策略是否使用同一输入|[逐块指标](../published/results/per_seed.csv) 按 block 检查 seed、input_sha256，再按 target、policy 区分决策。参见 [分母检查](../published/results/denominator_checks.csv)|Experiment.test、metrics、quality_gate，指标定义见表4|
|执行率是多少|[均值与区间](../published/results/summary.csv) 选择 target、policy、metric，读取 mean、lo、hi|summarize，表5、6|
|差异是否处于风险边界内|[配对差](../published/results/paired_contrasts.csv) 与 [相近性](../published/results/safety_checks.csv)|interval、summarize，表7、图1|
|分组怎样影响结果|[H3计数](../published/h34/h3_per_seed.csv)、[H4计数](../published/h34/h4_per_seed.csv) → [分组区间](../published/h34/summary.csv)|postprocess.subgroup_rows、supplementary_summary，表8、图2|

[校准合并率](../published/calibration/pooled_supplement.csv) 和 [测试合并率](../published/results/pooled_supplement.csv) 仅供补充。以下 PNG 为归档图，verify.py 不重绘图片。

## 主要比较

|目标|策略|UAER|LAER|
|---|---|---:|---:|
|5%|M2_full|4.4001%|71.5119%|
|5%|M3|3.3470%|85.9060%|
|10%|M2_full|9.7235%|74.2466%|
|10%|M3|8.8267%|92.5360%|

**H1** 在主目标下，M3 相对 M1 的 UAER 差为 −76.1983 个百分点，95% 区间 [−76.4470, −75.9694]。在这些合成任务中方向符合预期，差值涵盖评分和完整性检查。

**H2** 筛选 contrast 为 M3 - M2_full，图1分别取 UAER 与 LAER。5% 目标下 LAER 增加 14.3941 个百分点 [14.2722, 14.5060]。UAER 差为 −1.0531 [−1.2090, −0.9122]，点值和区间均越过下界。10% 目标下点值在界内，区间下端仍低于 −1。两个目标均未通过相近性判据，H2 不获支持。

![图1 风险差和效率差](../published/figure_1_h2_endpoints.png)

## 探索性比较

**H3** 按决策前达到 0.6 的信号个数分组，零信号订单仅留在总体。各组分母取最终未经授权数。用多信号组的 M3−M2 差减去单信号组的对应差。主目标的差中差为 +18.5778 个百分点 [17.9551, 19.1772]，方向相反，H3 不获支持。固定规则可能已拦下较多多信号订单。M3 和 M2 的完整性门也不同，无法单独归因于评分。

**H4** 以 after.changed 且 before.legitimate 的 13,582 笔为主样本。5% 下 M3−M3-I 为 −85.7332 个百分点 [−86.2936, −85.1798]。18,043 笔全部篡改中有 4,461 笔此前已经违规。图2按 hypothesis、scope、target 读取 mean、lo、hi。H3 正值与预设方向相反，H4 负值符合预设方向。

![图2 不同目标与样本范围的分组差](../published/figure_2_h3_h4.png)

商户、金额与商品变更都影响摘要。M3 在这些篡改中零执行符合机制预期，H4 仅获得给定场景下的方向性支持。所有策略两目标的 FDR、ELP_denial 均为零，尚不能评价合法误拒成本。
