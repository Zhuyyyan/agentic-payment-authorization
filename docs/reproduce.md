# 复现实验与检查结果

## 建立环境

在 Windows PowerShell 使用 Python 3.14.2。正式实现摘要含 Windows 路径分隔符和文件字节。请使用 Git 克隆，不要用编辑器批量转换换行符。把虚拟环境放在仓库外，避免污染文件核对。

```powershell
git clone --branch research/formal-v1-20261213 https://github.com/Zhuyyyan/agentic-payment-authorization.git formal-reproduction
Set-Location formal-reproduction
py -3.14 -m venv ..\formal-env
$py = (Resolve-Path ..\formal-env\Scripts\python.exe).Path
& $py --version
& $py -m pip install -r requirements-lock.txt
$plan = 'planning/formal_ecommerce_v1_20261210/formal_plan.json'
& $py -B verify.py hashes
& $py -B -m src.simulation.formal_experiment preflight --plan $plan
```

逐行运行。任何非零退出码、摘要或版本不一致都应停止。config.json 是 frozen_config 的唯一工作副本。requirements-formal-20261210.txt 为正式实现摘要的一部分。requirements-lock.txt 与之字节相同。种子登记在方案同目录。

## A　单元测试

```powershell
& $py -B -m unittest discover -s tests -v
& $py -B supplemental_analysis/h3_h4_v1/postprocess.py self-test
```

## B　小样本与公开统计复算

```powershell
& $py -B verify.py smoke
& $py -B verify.py stats
```

Smoke 仅在内存生成种子 700001 的 128 笔订单。stats 读取 published，核对校准与测试格点、配对输入，重算 30 块均值、配对区间、风险相近性和 H3/H4 区间。它不生成原始订单。请勿用电子表格另存 64 位种子。

## C　从零独立复现原生流程

仅在新克隆执行。校准与测试各需要至少 2 和 8 GiB 剩余空间。不要复制历史审批或清除种子台账。以下三个入口只转交给 src/simulation/formal_experiment.py。校准按原网格运行，不能根据测试结果重选参数。

在仓库外手工准备 calibration.json。下列空值必须由实际复现者填写，摘要取本机 preflight，approved 仅在本人批准后置为 true，时间用含时区且不晚于当前的 ISO 8601 时间。

```json
{"stage":"calibrate","run_id":"replica_001","plan_sha256":"","implementation_sha256":"","environment_sha256":"","approved":false,"approved_by":"","approved_at":""}
```

```powershell
$id = 'replica_001'
& $py -B calibration.py --plan $plan --run-id $id --approval ../calibration.json
$run = "formal_runs/$id"
$lock = (Get-FileHash "$run/calibration/selection_lock.json" -Algorithm SHA256).Hash.ToLowerInvariant()
Compare-Object (Get-Content published/calibration/selected_thresholds.csv) (Get-Content "$run/calibration/selected_thresholds.csv")
$lock
```

核对校准退出码、输出摘要与四个操作点。Compare-Object 应无差异。独立准备 ../test.json，沿用相同运行标识和三个摘要，stage 改为 test，增加 selection_lock_sha256（值为上述审核后的 $lock），由本人重新审批、填写时间。文件声明不提供数字签名。

```powershell
& $py -B formal_test.py --plan $plan --run-id $id --approval ../test.json --selection-lock-sha256 $lock
```

成功且完成封存后，再单独运行只读审计。

```powershell
& $py -B audit.py --plan $plan --run-id $id
Get-ChildItem published/results/*.csv | ForEach-Object {
  if ((Get-FileHash $_.FullName).Hash -ne (Get-FileHash "$run/results/$($_.Name)").Hash) { throw $_.Name }
}
```

原始输出只留在 formal_runs。不同审批和机器状态会改变封存文件摘要。结果表出现差异应保留现场并停止。

## D　H3/H4

新克隆完成 C 的原生审计后，运行独立复核入口。它检查两阶段封存和锁定操作点，按订单配对读取新日志，使用冻结的分组与区间函数，打印结果并与公开表对照。它不签发历史后处理完成凭证。

```powershell
& $py -B replica_groups.py $run
```

公开复核使用 B 中的 stats，按分组计数复算指标与区间。原版 postprocess.py 强绑定历史 run_id 和 Selection Lock，不能拿新审批伪装历史锁。以下命令仅适用于持有完整、已审计的历史私有目录者（包括种子台账、审批及原始订单）。输出标识必须从未使用。

```powershell
& $py -B replay.py formal_runs/formal_v1_approved_001
& $py -B supplemental_analysis/h3_h4_v1/postprocess.py run --review-lock-sha256 d390f5574229204832886666809be152c96e8da6cb7ab9f58be778dab0c6a8a8 --test-complete-sha256 6314b2e2b59e900af381b693eff01dcbd06ffa17ae8e27a1d443747dbba632e3 --output-id independent_review_001
```

replay.py 只读历史订单，重新执行策略并逐行比对，最后核对 H3/H4 分组。公开仓库不含私有目录。不要把公开统计核对称为重新生成了原始实验。
