# 正式版本与旧版差异

正式版本对应论文第 5–8 章、表 2–8 和图 1–2。只读比对采用已封存结果。论文压缩包仅提供文稿和图件。

|定位|正式口径与检查|
|---|---|
|src/simulation/generator.py|purchase / merchant。invest 只用于越权探针。潜在违规、硬约束注入、后续篡改可以重叠，最终标签取 after。旧转账示例不参与。|
|src/authorization/policies.py、runtime.py|共同硬门执行前复核。M1 仅授权，M2 的金额、新颖性、频率 OR 界值为 0.8、1、0.6。M2_full 五项 OR。M3-R 即 M3_no_risk，M3-I 即 M3_no_integrity。仅 M2_full、M3、M3-R 检查快照。|
|config.json、risk.py|额度占用（封顶 1）、商户新颖度、1−一致性、频率、环境的权重为 0.20、0.20、0.25、0.20、0.15。|
|planning 下 seed_registry.csv、published/calibration|两组各 30 个不重复种子，每块 1000 / 10000 笔。39 + 27 个候选，共 1980 行。种子以字符串读入，避免浮点截断。登记状态为运行前快照。|
|matched_review.py、formal_experiment.py|校准 UAER 达标后最大化 LAER，同分优先低 UAER、低 LER、小阈值。5% 和 10% 下 M2_full 分别用 0.65、0.75，M3 和 M3-I 用 t=0.325、0.375，分界为 t/2、t、0.70。未采用旧版默认分界。|
|src/simulation/metrics.py|UAER 分母为 88,032 笔未经授权订单，LAER、LER、FDR 为 211,968 笔合法订单（此处为总量，各块使用本块分母）。ER、OBS、AC 分母为全部订单。OBSERVE 算执行。ELP 三分项分别为越权执行金额最小单位之和除以100、合法拒绝数乘10、升级数，各除以本块 N 后相加。四计数为 N、合法、未经授权、合法升级。|
|formal_experiment.py 的 interval、summarize、audit|360 行策略块，按块先做配对差，30 块等权，NumPy default_rng(20261210) 重抽 2000 次，取线性分位数 2.5% 和 97.5%。旧 metrics.paired_ci 默认种子不适用。风险差点值及整个区间须在 ±1 个百分点内。10% 目标点值达标但区间越界。|
|supplemental_analysis/h3_h4_v1/postprocess.py|决策前五项 ≥0.6 的个数 K。H3 用 M3−M2，K≥2 减 K=1，K=0 留在总体。金额项未封顶不影响 0.6 判别。H4 用 after.changed 且 before.legitimate，敏感性分析分全部和既存违规。零分母不得补零。多重比较未校正。|
|requirements-lock.txt、evidence/preflight.log|Windows Python 3.14.2，NumPy 2.4.4、pandas 3.0.2、Matplotlib 3.10.9。只锁正式直接依赖。|

旧版试验与本版不共享统计推断。封存的协议文件保留准备时的状态文字，审批凭证不公开。SHA256 用于字节一致性核对，不能证明作者身份。
