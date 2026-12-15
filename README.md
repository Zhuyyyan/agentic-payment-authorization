# Agentic Payment Authorization

**电商委托支付的 Python 规则引擎与仿真** · Synthetic Data

用户让智能体代买一本书。金额没有超出预算，但付款前换了商户。系统应该在哪一步拦截？如果每遇到新商户都要求确认，又会打断多少正常订单？

## 核心发现

付款前多做一次检查，能否兼顾安全和购物体验？在 30 万笔合成测试订单中，5% 目标下 M3 的未经授权执行率为 3.3470%，合法执行率为 85.9060%。相比只检查委托范围的 M1，未经授权执行率更低，H1 获得条件性支持。

与覆盖相同五维信号的固定规则 M2_full 相比，M3 的合法执行率高出 14.3941 个百分点。但两者的风险差为 −1.0531 个百分点，95% 区间为 [−1.2090, −0.9122]，超出预设的 ±1 个百分点范围。两种策略都达标，仍不能据此认定同风险下的效率更高，H2 未获支持。

两项探索性分析保留了相反方向的证据。H3 的多信号组减单信号组差中差为 +18.5778 个百分点，方向与预设相反。H4 的篡改前合法主样本中，M3 相对移除完整性门的版本低 85.7332 个百分点，仅支持给定篡改场景下的机制判断。

## 为什么要在执行前再检查

这个项目把两次判断分开。第一次判断购物委托是否允许这笔订单，并根据风险信号决定是否需要用户确认。第二次在模拟执行前重新检查授权，部分策略还比较两份交易快照。六种策略共用同一批订单，便于追踪每条规则的代价。

[架构与执行顺序](docs/architecture.md) · [实验设计](docs/experiment-design.md) · [结果与数据](docs/results.md) · [运行记录](evidence/execution/README.md)

## 六种策略

六种策略共用授权边界。M1 只检查委托范围。M2 对金额、新商户和购买频率设置固定升级条件。M2_full 在五个维度中任一信号达到共同阈值时升级。M3 对五维加权分数分级。M2_full 和 M3 都在执行前比较订单摘要。M3-R 移除风险分级，M3-I 移除摘要检查，用来分别观察两项控制的作用。详见[策略表](docs/experiment-design.md)。

## 一笔订单怎样走过引擎

```mermaid
flowchart LR
    A[结构化委托和订单快照] --> B[授权边界与策略决策]
    B --> C[执行前复核硬约束]
    C --> D[按策略核对快照]
    D --> E[最终动作与审计字段]
    E --> F[按种子块汇总和配对比较]
```

从 [runtime.execute](src/authorization/runtime.py) 开始读，沿 [policies.decide](src/authorization/policies.py) 查看哪些信号触发升级，再到 [metrics](src/simulation/metrics.py) 看动作如何进入分母。完整入口索引见 [代码地图](docs/code_inventory.md)。

## 实验设计与指标

运行标识为`formal_v1_approved_001`。30 个种子各生成 1,000 笔校准订单，另 30 个种子各生成 10,000 笔测试订单。5% 为主校准目标，10% 为补充。风险向量依次为金额占比、商户新颖性、意图偏离、购买频率和环境异常，预设权重为 0.20、0.20、0.25、0.20、0.15。测试使用 [锁定的操作点](published/calibration/selected_thresholds.csv)。配对 Bootstrap 按块等权，重抽 2,000 次，随机种子为 20261210。

UAER 以未经授权订单为分母，LAER 与合法升级率 LER 以合法订单为分母。每个测试种子块独立计算，再对 30 块等权汇总。

## 主要结果

|5% 目标|未经授权执行率 UAER|合法执行率 LAER|
|---|---:|---:|
|五维固定规则 M2_full|4.4001%|71.5119%|
|风险分级 M3|3.3470%|85.9060%|

执行包括 `AUTO_EXECUTE` 和带监测标记的 `OBSERVE`。`ESCALATE` 只表示暂停。两种策略均达标，但风险差的区间超出预设容许范围，因此不能把 LAER 的差异解释为同风险下的效率优势。

![两个校准目标下 M3 相对 M2_full 的执行率差](published/figure_1_h2_endpoints.png)

图 1 中的差值为 M3 减 M2_full，横轴单位为百分点。左图灰色区域表示 ±1 个百分点的风险相近性范围，误差线为配对 Bootstrap 95% 置信区间。

在多信号订单中，M2 固定规则已经拦下较多违规订单。M3 相对它的额外降幅反而更小。快照检查则按设计拦下了三类合成篡改。分组数据和第二幅图见 [探索性结果](docs/results.md)。

## 快速验证

在仓库根目录使用 Windows x64 上的 PowerShell 和 Python 3.14.2。下列命令不启动正式校准或测试。逐行执行，若失败请先查看 [复现说明](docs/reproduce.md)。

```powershell
py -3.14 -m venv ..\formal-env
$py = (Resolve-Path ..\formal-env\Scripts\python.exe).Path
& $py --version
& $py -m pip install --only-binary=:all: -r requirements-lock.txt
& $py -m pip check
$plan = 'planning/formal_ecommerce_v1_20261210/formal_plan.json'
& $py -B verify.py hashes
& $py -B -m src.simulation.formal_experiment preflight --plan $plan
& $py -B -m unittest discover -s tests -v
& $py -B verify.py smoke
```

`smoke` 在内存中让六种策略处理 128 笔合成订单。`stats` 读取 [逐块结果](published/results/per_seed.csv)，复算汇总、配对差值和探索性区间。它不生成原始订单。完整校准、测试与审计入口另有审批及空间要求。

## 正式结果复核与从零运行

正式入口为 calibration.py、formal_test.py、audit.py。src/main.py 用于早期实验兼容。

**复核已有结果**　运行 `& $py -B verify.py stats`，再用 `& $py -B supplemental_analysis/h3_h4_v1/postprocess.py self-test` 检查分组实现。前者校验已发布的统计量，后者只使用独立夹具。

**从零运行**　另建干净工作区，按[正式复现步骤](docs/reproduce.md)依次完成预检、独立审批、校准、锁定、测试和审计。补充分析还需要本次测试的逐笔输出与完成摘要。公开汇总表无法代替这些输入。

## 研究局限与未来工作

- [正式运行摘要](evidence/execution/README.md) 与 [后续测试和重放](docs/testing.md) 分开记录。逐笔日志和真实审批留在私有工作区。
- 只模拟已确认的购物指令，不接入支付平台。标签、信号分布和权重由研究者设定。样本未覆盖合法拒绝成本，升级后的用户选择也未建模。
- 摘要依赖可信快照，不能提供身份认证。当前时间参与过期判断但未绑定到摘要。具体边界见 [架构说明](docs/architecture.md)。
- 代码、文档与复核脚本使用 AI 辅助。

后续研究可在独立数据上检验权重敏感性，并将可信时钟与用户审批行为纳入研究设计。
