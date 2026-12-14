# 代码地图

|从哪个问题开始|入口|下一步|
|---|---|---|
|如何快速检查本机环境|verify.py hashes / smoke / stats|见 [验证层次](testing.md)|
|谁选择阈值|calibration.py → Experiment.calibrate|matched_review.policy_options 与 choose_threshold|
|同一订单怎样交给六个策略|formal_test.py → Experiment.test|generator.generate、runtime.execute、metrics.metrics|
|谁保留审计字段|src/authorization/audit.py|digest 与 complete；不同于根目录 audit.py|
|怎样检查封存和分块结果|audit.py → Experiment.audit|_audit_calibration、_verify_seal、summarize|
|怎样重复策略计算|replay.py|需要完整历史订单及决策，见 [复现要求](reproduce.md)|
|分组分析如何运行|postprocess.py 的 run / verify|历史审查锁绑定；新复现用 replica_groups.py|

## 历史代码的依赖

src/main.py 进入早期 experiments.run。正式运行器从 matched_review 导入两项阈值函数，该模块仍导入 experiments.evaluate，后者依赖 sensitivity。matched_review.run 另依赖私有预实验目录，不是本版校准入口。robustness.py 等即使不处于主执行路径，也属于冻结摘要。不要为了精简文件名而移除这些模块。

## 文件索引

- [audit.py](../audit.py)
- [calibration.py](../calibration.py)
- [formal_test.py](../formal_test.py)
- [replay.py](../replay.py)
- [replica_groups.py](../replica_groups.py)
- [src/__init__.py](../src/__init__.py)
- [src/authorization/__init__.py](../src/authorization/__init__.py)
- [src/authorization/audit.py](../src/authorization/audit.py)
- [src/authorization/mandate.py](../src/authorization/mandate.py)
- [src/authorization/policies.py](../src/authorization/policies.py)
- [src/authorization/risk.py](../src/authorization/risk.py)
- [src/authorization/runtime.py](../src/authorization/runtime.py)
- [src/main.py](../src/main.py)
- [src/simulation/__init__.py](../src/simulation/__init__.py)
- [src/simulation/experiments.py](../src/simulation/experiments.py)
- [src/simulation/formal_experiment.py](../src/simulation/formal_experiment.py)
- [src/simulation/generator.py](../src/simulation/generator.py)
- [src/simulation/matched_review.py](../src/simulation/matched_review.py)
- [src/simulation/metrics.py](../src/simulation/metrics.py)
- [src/simulation/robustness.py](../src/simulation/robustness.py)
- [src/simulation/sensitivity.py](../src/simulation/sensitivity.py)
- [supplemental_analysis/h3_h4_v1/postprocess.py](../supplemental_analysis/h3_h4_v1/postprocess.py)
- [tests/test_ecommerce.py](../tests/test_ecommerce.py)
- [tests/test_formal_b1.py](../tests/test_formal_b1.py)
- [tests/test_formal_experiment.py](../tests/test_formal_experiment.py)
- [tests/test_formal_round2.py](../tests/test_formal_round2.py)
- [tests/test_formal_round3.py](../tests/test_formal_round3.py)
- [tests/test_invariants.py](../tests/test_invariants.py)
- [tests/test_mandate.py](../tests/test_mandate.py)
- [tests/test_metric_review.py](../tests/test_metric_review.py)
- [tests/test_policies.py](../tests/test_policies.py)
- [tests/test_runtime.py](../tests/test_runtime.py)
- [verify.py](../verify.py)
