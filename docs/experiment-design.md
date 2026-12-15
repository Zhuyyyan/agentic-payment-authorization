# 如何锁定阈值并比较策略

[正式方案](../planning/formal_ecommerce_v1_20261210/formal_plan.json) · [种子登记](../planning/formal_ecommerce_v1_20261210/seed_registry.csv) · [参数](../config.json) · [分组协议](../supplemental_analysis/h3_h4_v1/protocol.md)

## 样本与标签

Synthetic Data。使用 random.Random(seed)，20% 概率抽取潜在违规，类型为商户替换、重复购买、意图偏离。按情景中心加入标准差 0.18 的噪声，截断至 [0,1]。正常订单也可能出现高风险信号。随后分别以 6% 概率注入硬约束异常和执行前变更。事件可能重叠，不能相加作为最终违规率。

校准为 30 × 1,000，测试为另一组 30 × 10,000。登记文件是方案冻结时的快照，实际占用取决于本地台账。64 位种子按十进制字符串读取。每块的两项目标和六种策略使用同一输入摘要，360 行策略块对应 300,000 笔独立测试订单。

## 规则与校准

令 A=min(amount/limit,1)，P=novelty，Q=1−consistency，V=velocity，E=environment。[评分函数](../src/authorization/risk.py) 计算 R=0.20A+0.20P+0.25Q+0.20V+0.15E。权重预设，R 不是支付损失概率。

|策略|通过硬约束后的初始动作|执行前摘要拒绝|
|---|---|---|
|M1|执行|否|
|M2|A≥0.8、P≥1 或 V≥0.6 时升级，否则执行|否|
|M2_full|max(A,P,Q,V,E)≥t 时升级，否则执行|是|
|M3|按 R 分级|是|
|M3_no_risk（M3-R）|执行|是|
|M3_no_integrity（M3-I）|沿用同目标的 M3 分级|否|

M3 按 t/2、t、0.70 依次切分自动执行、观察执行、升级、拒绝。临界点进入更高一级。config.json 中的默认 thresholds 不代替校准操作点。

候选从 0.025 起按 0.025 递增，M2_full 至 0.975，M3 至 0.675。每块 39+27 项，共 1,980 行。对满足块均 UAER 上限的候选最大化 LAER。平局按更低 UAER、更低 LER、更小 t 依次处理。无可行点时停止，不用测试集补选。

|校准目标|M2_full 的 t|M3 的三个分界|
|---|---:|---|
|5% 主分析|0.650|0.1625、0.325、0.70|
|10% 补充分析|0.750|0.1875、0.375、0.70|

## 统计约定

[metrics.py](../src/simulation/metrics.py) 在每块分别统计 N、N_legitimate、N_unauthorized 和 N_legitimate_escalated。UAER 分母为未经授权数。LAER、LER、FDR 分母为合法数，分别衡量执行、升级、拒绝。ER、OBS、AC 均以 N 为分母。ELP 三项分别为未经授权且已执行的金额和除以100、合法拒绝数乘10、升级数乘1，再各除以 N。仅解释为模拟损失代理。

先算每块比率或配对差，再对 30 块等权。正式 interval 使用 NumPy default_rng(20261210) 有放回重抽 2,000 组完整块，取均值的 2.5% 和 97.5% 线性分位数。合并比率仅补充。H2 主端点为 5% 目标的 M3−M2_full LAER 差，解释以 UAER 差的点值和整个区间均位于 ±1 个百分点为前提。H3/H4 为探索性，零分母标记不可估计，不删块或填零。区间未做多重比较校正，条件于生成机制和锁定操作点。
