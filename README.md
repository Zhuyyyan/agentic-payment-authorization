# Agentic Payment Authorization · AI 购物代理的支付授权

用户委托 AI 下单，付款前商户却换了。即使单笔金额仍未超过用户设定的授权上限，代理还能直接付款吗？

这个 Python 规则引擎把授权拆成两次判断。下单时根据委托范围和风险信号选择动作，付款前再核对订单。实验关心两个问题：能拦下多少越权付款？又有多少合法订单需要用户接手？

[安装与复现](docs/reproduce.md) · [追踪一笔订单](docs/decision_trace.md) · [代码架构](docs/architecture.md) · [实验设计](docs/experiment-design.md) · [图 1](published/figure_1_h2_endpoints.png) · [图 2](published/figure_2_h3_h4.png) · [结果索引](docs/results.md) · [测试](docs/testing.md)

**30,000 笔校准，300,000 笔独立测试，全部为 Synthetic Data。** 在 5% 主目标下，M3 执行了 **3.3470%** 的未经授权订单和 **85.9060%** 的合法订单。与五维固定规则相比，合法执行率高出 14.3941 个百分点，但两者未通过风险相近性检验。

## 同一批订单，六种授权方式

|策略|通过硬约束后如何决策|UAER ↓|LAER ↑|LER ↓|
|---|---|---:|---:|---:|
|M1|直接执行|79.5453%|100.0000%|0.0000%|
|M2|金额、新商户或频率触发升级|28.3002%|73.4343%|26.5657%|
|M2_full|五维任一越线即升级，核对快照|4.4001%|71.5119%|28.4881%|
|**M3**|**五维加权分级，核对快照**|**3.3470%**|**85.9060%**|**14.0940%**|
|M3-R|保留快照核对，去除风险分级|60.2794%|100.0000%|0.0000%|
|M3-I|保留风险分级，去除快照核对|16.7789%|85.9060%|14.0940%|

[5% 目标下的块均值](published/results/summary.csv)按 30 个测试种子等权计算。UAER 以未经授权订单为分母，LAER 和 LER 分别为合法订单的执行率和升级率。执行包括直接付款和带监测标记的付款（`OBSERVE`）。升级表示暂停，未模拟人工批准后的行为。

- **H1 · 方向符合预期。** M3 比 M1 的 UAER 低 76.1983 个百分点。
- **H2 · 不支持。** M3 和 M2_full都低于 5%，但 M3 减 M2_full 的 UAER 差为 −1.0531 个百分点，95% 区间 [−1.2090, −0.9122] 超出预设边界。不能据此断言两者在相近风险下存在效率优势。
- **H3 · 探索性，不支持。** 多信号组相对单信号组的 UAER 差中差为 +18.5778 个百分点，与预期方向相反。
- **H4 · 探索性，方向符合预期。** 在篡改前合法的 13,582 笔篡改订单中，M3 相对 M3-I 的 UAER 差为 −85.7332 个百分点，仅反映指定篡改场景下的机制表现。

![图 1　M3 与 M2_full 在两个目标下的风险差和效率差](published/figure_1_h2_endpoints.png)

**图 1**　差值单位为百分点，误差线为配对 Bootstrap 95% 区间。灰色区域标示 UAER 差的 ±1 个百分点容许范围。10% 补充目标下，M3 与 M2_full 的 UAER 分别为 8.8267% 和 9.7235%，差值的区间仍越界。[配对统计](published/results/paired_contrasts.csv) · [相近性判定](published/results/safety_checks.csv)

## 从委托到执行

```mermaid
flowchart LR
  A[购物委托和订单] --> B[检查硬约束]
  B --> C[策略决策]
  C --> D[执行前复查硬约束]
  D --> E[按策略核对快照]
  E --> F[执行 / 观察执行 / 升级 / 拒绝]
  F --> G[记录决策与原因]
```

所有策略均检查单笔金额上限、币种、商户限制和授权状态。本轮生成器以整数最小货币单位生成 amount；运行时 `hard_check()` 接受有限的整数或浮点数值，并检查正值与单笔上限，但不强制金额必须为整数。实现见 [授权规则](src/authorization/mandate.py)、[策略](src/authorization/policies.py) 和 [执行器](src/authorization/runtime.py)。M3 对预算占比、商户新颖性、意图偏离、购买速度和环境异常加权。权重由研究者预设，评分只用于选择动作。

[独立校准](published/calibration/selected_thresholds.csv)使用 30 × 1,000 笔订单，在满足 UAER 上限的候选中最大化 LAER。锁定阈值后，另取 30 × 10,000 笔测试订单，包含 211,968 笔合法订单和 88,032 笔未经授权订单。六种策略和两个目标共用订单。按完整种子块配对重抽 2,000 次，随机种子为 `20261210`。[参数、分母与平局规则](docs/experiment-design.md)

![图 2　按信号数量和篡改前合法性分组的比较](published/figure_2_h3_h4.png)

**图 2**　H3 比较 M3 与 M2 的未经授权执行率差如何随信号数量变化。两者还存在完整性检查差异，不能单独归因于评分。H4 比较 M3 与 M3-I，主样本排除原本已越权的订单。两项探索性分析均未做多重比较校正。[分组协议](supplemental_analysis/h3_h4_v1/protocol.md) · [探索性结果](published/h34/summary.csv)

## 在本地验证

Windows x64，Python 3.14.2。在新克隆根目录打开 PowerShell，确认解释器版本后逐行运行。任何一步失败都应停止。

```powershell
py -3.14 -m venv ..\formal-env
$py = (Resolve-Path ..\formal-env\Scripts\python.exe).Path
& $py --version
& $py -m pip install --only-binary=:all: -r requirements-lock.txt
& $py -m pip check
& $py -B verify.py hashes
& $py -B verify.py smoke
& $py -B verify.py stats
```

Smoke 在内存中运行 128 笔合成订单。stats 从公开分块表复算统计量和区间。完整复跑请按[复现指南](docs/reproduce.md)在独立目录依次预检、审批、校准、锁定、测试、审计和分组复核。仓库中的[正式运行摘要](evidence/execution/README.md)是历史运行的公开索引，不是原始控制台日志；128 笔 Smoke 和公开统计复算也不等于重跑正式的 300,000 笔测试。逐笔合成订单、阶段审批材料、私有机器路径与控制台日志未随仓库公开，因此公开材料不能逐笔重建历史正式运行，也不构成对私有原始运行材料的独立鉴证。

## 结论边界

标签和信号分布由生成器设定，区间衡量仿真波动。风险目标不能直接用于真实支付。合法拒绝率在本实验中均为零，尚不足以评估误拒成本。ELP 仅为模拟损失代理。

摘要只能检测覆盖字段的变化，无法认证身份或替代数字签名。可信时间、累计预算、并发与重放防护仍需实现和验证。后续应以独立标注数据检验信号分布与权重敏感性。

代码、文档和复核脚本使用了 AI 辅助。引用信息见 [CITATION.cff](CITATION.cff)。仓库未附 LICENSE。
