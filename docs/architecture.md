# 从购物委托到执行记录

整个流程在本地内存和文件系统中运行。没有银行 API、凭据输入或真实资金流。最小追踪单位是同一订单的两份快照。

## 输入契约

[生成器](../src/simulation/generator.py) 输出 before、after。tx_id 与 order_id 在两份快照中一致。委托字段包括 authorized_agent、allowed_operations、limit、allowed_currency、blocked_payees、expires 和 revoked。limit 为单笔上限，金额以最小货币单位表示。order 含商品、类别、数量和重复购买标记，shopping_intent 表示已确认的购物任务。

购物订单的 payee_type 为 merchant。invest 是越界操作探针。before.legitimate 表示注入硬约束异常之后、执行前篡改之前的标签。after.legitimate 用于最终指标。评分器不读取这两个标签。

## 最终决策的优先顺序

1. [decide](../src/authorization/policies.py) 对 before 运行 [hard_check](../src/authorization/mandate.py)。非法数值、主体不符、撤销、过期、越权、超额、币种不符或禁止商户直接触发拒绝。通过后按策略得到初始动作。
2. [execute](../src/authorization/runtime.py) 对所有策略和所有初始动作再次检查 after。若失败则将动作改为 DENY，原因加 runtime_ 前缀。升级状态也经过复核。
3. [digest](../src/authorization/audit.py) 对指定字段按键排序序列化并计算 SHA256。各策略都记录两份摘要，只有 M2_full、M3 和 M3_no_risk 把差异作为拒绝条件。若硬约束和摘要同时失败，最终 reason 会被 integrity_mismatch 覆盖，不能把原因字段当成所有触发条件的集合。
4. 写入最终 decision、executed、amount、legitimate、timestamp 和审计字段。只有 AUTO_EXECUTE 与 OBSERVE 记为执行，后者同时计入 OBS。AC 只检查必需字段存在且非空值，不认证内容。

例如，一笔仍在额度内的订单更换为另一家未禁用商户时，硬约束可能继续通过。M3 会发现 payee 改变并拒绝。M3-I 没有这道门，是否执行取决于初始决策和最终硬约束。该例仅说明控制流。

## 信任边界

expires 纳入摘要，now 未纳入，hard_check 使用 now ≥ expires 判定过期。错误的时钟输入可能改变判断。后续应由执行端独立取可信时间并测试跨期和回拨。快照可同时被替换、核验后再次变更、跨订单预算和用户审批行为均不在当前保证范围内。

## 程序与文件边界

[正式运行器](../src/simulation/formal_experiment.py) 在写入前检查冻结清单、种子登记、环境与审批。校准封存后，测试核验 Selection Lock 并按块读取同一输入。原生 audit 检查封存、校准重放、决策字段和统计一致性。另行执行的 [replay.py](../replay.py) 才会用历史测试订单逐条重新执行策略。详见 [运行与验证](testing.md)。
