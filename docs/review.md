# 工程审查入口

|审阅任务|核对依据|
|---|---|
|追踪政策边界和最终动作|[执行顺序和快照](architecture.md)|
|检查输入隔离、校准与分母|[实验设计](experiment-design.md)|
|从汇总回到逐块结果|[结果映射](results.md)|
|区分执行和事后重放|[执行记录](../evidence/execution/README.md) 与 [验证说明](testing.md)|

本版本保留完整冻结实现。src、tests 中的 Python 文件路径与字节以及 requirements-formal-20261210.txt 共同决定实现摘要。协议、假设和后处理脚本另由 review_lock.json 绑定。文档调整不能改变这些文件。历史资料中的审批状态对应其形成时点，不能充当新运行的授权。
