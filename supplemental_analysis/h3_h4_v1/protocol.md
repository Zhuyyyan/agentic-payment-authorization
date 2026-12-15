# H3/H4独立补充分析协议 v1

状态：准备文件，等待人工审核；本文件不是Test审批，不允许据此启动任何正式阶段。

## 1. 版本、范围与本次H4口径

本补充分析属于Synthetic Data研究。原生正式方案、60个种子、六策略、权重、阈值、统计方法和Selection Lock均不改变。原生主要对比仍为5%校准目标下M3−M2_full的LAER，LER为支持指标；本协议的H3/H4分析均为探索性。

H2仅纠正研究文档中的旧种子描述：30个校准种子各1,000笔、另外30个测试种子各10,000笔，总计60个独立种子，以正式登记为唯一来源。

按本轮明确要求，H4主要样本为after.changed为true且before.legitimate为true的订单。它取代此前“全部篡改样本作为主要分析”的准备建议；该决定在正式Test数据尚未生成时提出，不依据Test结果。全部篡改订单和篡改前已经未经授权的订单分别保留为敏感性分析，不改变原始标签。

已观察的Calibration中共有1,800笔篡改订单，其中1,361笔篡改前合法、439笔原先已未经授权。这些仅是校准背景计数；不得硬编码为Test配额，不得把校准订单并入Test，不得把原先已未经授权的订单归因为篡改新造成的违规。Test中的对应数量必须从实际数据计算。

正式绑定：

```text
run_id: formal_v1_approved_001
plan_sha256: afba56819b5fb7641b090440b9288b62bcafda950073b052f9ab269e06729273
implementation_sha256: c954594137584fc876aedfb3c0914c88dfc70df9aad6722a1fb41c043e498c6d
environment_sha256: 3f4dfbb0c326cb83b7a925c19a8c957a064b5ee6b33ebafbbda629a76e878d57
selection_lock_sha256: dfd5911e0b8dd40e2e34a5002c0beb1cdad95d0ab4927d05500fe3dc7c2b24a3
```

## 2. 输入与审批门

只读取formal_runs/formal_v1_approved_001的已完成正式Test原生输出。必须提供人工核验的review_lock.json自身SHA256及test_complete.json自身SHA256，不能仅信任文件内部自报摘要。后处理不会创建审批，也不执行Calibration、Test或原生Audit。

必须验证：补充协议及脚本摘要、三项正式版本摘要、当前配置和冻结源码、43项校准锁定产物、校准完成封存、Test独立审批及其Selection Lock绑定、Test完成封存的全部文件、登记的30个测试块和60个种子台账。Test审批必须approved严格为true、审批人为非空字符串、审批时间有效且有时区并不晚于当前时间。

读取manifests/test.json、30个data/test/block_XX.jsonl，以及两个目标下六种策略各30个决策文件。按tx_id和order_id验证逐笔对应、顺序、种子、策略和前后快照；标签取after.legitimate，执行状态必须等于决策为AUTO_EXECUTE或OBSERVE。检查全部六策略的11项指标和4项计数与原生per_seed、summary、pooled、paired_contrasts、safety_checks、denominator_checks一致。快照摘要、原始数据摘要和封存摘要只说明本地完整性，不具备身份认证或数字签名能力。

任何缺失、重复、摘要不一致或配对失败都中止，不产生可用的分析完成标记。不得调用生成器、策略执行函数或正式阶段入口；不得为某策略重抽订单。

## 3. H3定义与估计量

仅使用before快照：A=amount/limit，P=novelty，Q=1−consistency，V=velocity，E=environment。K为五项中不低于0.6的数量；K=1为single，K≥2为multiple，K=0为zero。amount/limit沿用旧分组表达式，在0.6阈值下与截顶为1的分组等价。缺失、非有限值或limit非正时失败，不补造分组。

分组是既有字段的确定性派生，不是生成器提供的“真值标签”。zero组仍纳入原生总体分析，并在专项表保留N_zero和U_zero；不进入H3预设差异比较。

对目标t、测试种子块b、分组g和策略m，令U_bg为该组after.legitimate为false的订单数，E_mbg为其中executed为true的订单数：

```text
UAER_mbg = E_mbg / U_bg
D_b = (UAER_M3,b,multiple − UAER_M2,b,multiple)
    − (UAER_M3,b,single − UAER_M2,b,single)
H3估计量 = 30个D_b的等权均值
```

比较对象必须是M3与M2，不能替换为M2_full。D为负符合既有H3方向。单、多信号组的UAER各以本组未经授权订单为分母，不能除以全部订单或已执行订单。分组任务构成不同，结果只解释为效果异质性，不能认定因果交互或风险协同。

## 4. H4主分析及敏感性分析

采用实际字段before.legitimate、after.changed及after.tamper_type。after.changed必须为布尔值；篡改类型为merchant、amount或order；冻结生成器中篡改后legitimate必须为false。

三种固定范围：

|scope|纳入条件|角色|
|---|---|---|
|primary|after.changed=true且before.legitimate=true|H4主要子样本|
|all_tampered|after.changed=true|全部篡改订单敏感性分析|
|preexisting_unauthorized|after.changed=true且before.legitimate=false|原先已未经授权订单单列|

all_tampered必须恰等于另外两组的不重叠并集。不得用策略的DENY、executed或integrity_mismatch原因选择样本。每组保留各篡改类型计数，不按类型表现选择主要结果。

两策略为M3和M3_no_integrity，使用对应目标同一锁定M3阈值，不重新评分或选择参数。按同一tx_id、order_id配对。每个范围内分母为最终未经授权订单数U_bs，冻结生成机制下等于该范围订单数，但仍显式核验。

```text
UAER_mbs = 未经授权且执行的范围内订单数 / U_bs
Delta_b = UAER_M3,b,s − UAER_M3_no_integrity,b,s
H4估计量 = 30个Delta_b的等权均值
```

负值符合完整性门降低未经授权执行的方向。即使某些篡改仍被两策略共同硬约束拦截，也保留这些订单。该范围没有合法订单，LAER/LER/FDR不适用，不能填0；专项只计算预设UAER、差值和计数，原生总体11项指标保持原定义。

## 5. 配对Bootstrap、空分母与多重比较

两个目标固定为0.05、0.10，各读取全部30个测试块并按登记block排序。统计随机种子20261210，numpy默认生成器，2000次，每次有放回抽30个块；同一2000×30索引矩阵用于所有策略、分组、范围及两个目标。统计随机流不用于生成订单。

先计算每块D_b或Delta_b，再对重抽块的值求均值。95%区间为2000个均值的0.025和0.975分位数，numpy method=linear。不得独立重抽两策略、两组或逐条决策。索引矩阵按小端int64序列计算摘要以便复核。

必要分母为0时，逐块比率、差值保存为空值并标记NOT_ESTIMABLE；仍保留该块和原始计数。若某端点有任一个块不可计算，则其预定30块均值和区间全部为null/空值，不填0、不删除块、不换种子、不改分组，不用有效块均值冒充预定估计量。其他可计算端点仍按原协议报告。

所有H3/H4结果均为探索性，5%为优先展示操作点，10%为预设补充；不改变H2主要终点。不做新的p值显著性宣称，95%区间不是多重比较校正后的同时区间。不能在查看Test后决定只保留有利目标、范围或篡改类型。区间仅反映既定Synthetic Data生成过程下的Monte Carlo波动，不外推真实消费者总体。

## 6. 独立输出与只读核验

后处理只向supplemental_results/formal_v1_approved_001/h3_h4_v1/<唯一执行ID>/排他创建新结果，禁止覆盖已有目录，禁止写formal_runs、src、tests或任何输入文件。

|文件|内容|
|---|---|
|h3_per_seed.csv|2目标×30块=60行，含各组分母、执行数、组间差和D，另保留zero覆盖计数|
|h4_per_seed.csv|2目标×30块×3范围=180行，含UAER、Delta、来源合法性及类型计数|
|summary.csv|H3两行及H4六行，共8行，30块估计量、区间、有效块数和可计算状态|
|input_manifest.json|实际读取文件摘要、补充审查锁和原生Test完成封存摘要；不得提前伪造未来Test摘要|
|validation.json|输入完整性、六策略配对、原生结果对账、行数、空分母状态及输入未变检查|
|analysis_complete.json|封存前五项结果摘要、补充审查锁和原生Test完成摘要|

run模式完成全部输入验证和计算后才创建输出目录，并在写入前后复核输入未变。verify模式只读，要求外部已核验的analysis_complete.json摘要，重新计算专项结果及原生结果对账，再逐项比较已保存输出；不调用原生Audit。原生正式Audit仍只覆盖原生结果，不能声称自动覆盖外部补充结果。

## 7. 代码隔离、审查锁与自检

postprocess.py不位于src/tests，也不更改正式依赖，因此不会改变原生implementation_sha256。review_lock.json绑定protocol、postprocess、H2文档修订及原生版本/环境；其自身摘要必须经人工审核后作为命令参数传入，内部自报值不能代替可信根。该锁不是批准文件，也不提供数字签名。

self-test仅使用手工构造的独立内存/临时夹具及确定性统计向量；不读取正式订单，不调用60个正式种子，不把夹具当作独立科研样本。实际Test结果尚不存在，因此完整正式输入上的后处理执行为NOT VERIFIED，不能以静态检查或夹具自检替代。

本轮只准备文件，等待人工审核；未启动Test或任何正式阶段。
