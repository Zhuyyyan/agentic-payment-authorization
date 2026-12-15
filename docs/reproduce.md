# 复现实验与检查结果

## 适用版本与复现层次

从默认分支 `main` 新克隆。公开基准为 `formal_v1_approved_001`，下文的 `replica_001` 是独立运行标识。两者共用正式方案和种子登记，各自保存审批、输出和封存记录。

本项目区分两种复现层次：

- **A/B 快速验证**：核验冻结文件、运行测试、执行 128 笔 Smoke，并复算已发布的公开统计。该路径不会重新生成 30 万笔正式测试订单。
- **C/D 独立重跑**：在新工作区、人工审批和足够磁盘空间下，重新执行校准、测试、审计及 H3/H4 分组。该路径会生成新的合成数据，必须由执行者单独批准。

仅检查公开结果时止于 B。约束和数据来源见 [实验设计](experiment-design.md) 与 [执行摘要](../evidence/execution/README.md)。本页所有命令均假设从仓库根目录运行。

GitHub Actions 工作流会在配置的 push、pull request 或手动触发事件中执行与快速验证相对应的环境、冻结文件、测试、Smoke 和公开统计检查。CI 通过表示该次检出满足这些自动化检查条件；它不代表工作流重新生成了正式校准集、30 万笔正式测试订单或历史审计文件。要开展新的正式运行，仍须按 C/D 步骤在新工作区单独准备并批准阶段文件。


## 建立环境

在 Windows PowerShell 使用 Python 3.14.2。正式实现摘要含 Windows 路径分隔符和文件字节。请使用 Git 克隆，不要用编辑器批量转换换行符。把虚拟环境放在仓库外，避免污染文件核对。

```powershell
git clone https://github.com/Zhuyyyan/agentic-payment-authorization.git formal-reproduction
Set-Location formal-reproduction
py -3.14 --version  # 确认输出 Python 3.14.2 后继续
py -3.14 -m venv ..\formal-env
$py = (Resolve-Path ..\formal-env\Scripts\python.exe).Path
& $py --version
& $py -m pip install --only-binary=:all: -r requirements-lock.txt
& $py -m pip check
$plan = 'planning/formal_ecommerce_v1_20261210/formal_plan.json'
& $py -B verify.py hashes
& $py -B -m src.simulation.formal_experiment preflight --plan $plan
```

逐行运行。每次调用 Python 后检查 $LASTEXITCODE。任何非零退出码、摘要或版本不一致都应停止。预检是只读检查，不签发审批；输出中的 approval_required=true、data_generation_authorized=false 表示正式数据生成仍需执行者另行准备并批准对应阶段的审批文件。不得复制历史审批文件。config.json 是 frozen_config 的唯一工作副本。requirements-formal-20261210.txt 为正式实现摘要的一部分。requirements-lock.txt 按本机正式解释器当前安装的包元数据递归展开 Windows x64 运行依赖，共 13 个精确版本。只包含默认运行依赖，不含可选扩展和安装工具。原预检只绑定解释器与三个直接依赖，无法追溯证明历史运行时每个间接包的版本。种子登记在方案同目录。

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

Smoke 仅在内存生成种子 700001 的 128 笔订单。stats 读取 published，核对校准与测试格点、配对输入，重算 30 块均值、配对区间、风险相近性和 H3/H4 区间。它不生成原始订单，也不会重绘 published 下的图形。请勿用电子表格另存 64 位种子。

## C　从零独立复现原生流程

仅在新克隆执行。校准与测试各需要至少 2 和 8 GiB 剩余空间。不要复制历史审批或清除种子台账。以下三个入口只转交给 src/simulation/formal_experiment.py。校准按原网格运行，不能根据测试结果重选参数。

读取 [正式配置](../config.json) 和 [种子登记](../planning/formal_ecommerce_v1_20261210/seed_registry.csv)。预检通过不会签发审批。不要在已使用的运行目录上调用入口。

在仓库外手工准备 calibration.json。下列空值必须由实际复现者填写，摘要取本机 preflight，approved 仅在本人批准后置为 true，时间用含时区且不晚于当前的 ISO 8601 时间。

```json
{"stage":"calibrate","run_id":"replica_001","plan_sha256":"","implementation_sha256":"","environment_sha256":"","approved":false,"approved_by":"","approved_at":""}
```

```powershell
$id = 'replica_001'
& $py -B calibration.py --plan $plan --run-id $id --approval ../calibration.json
$run = "formal_runs/$id"
$lock = (Get-FileHash "$run/calibration/selection_lock.json" -Algorithm SHA256).Hash.ToLowerInvariant()
$csv = @(Get-ChildItem published/calibration/*.csv)
if ($csv.Count -ne 4) { throw 'Expected four calibration tables' }
$csv | ForEach-Object {
  if ((Get-FileHash $_.FullName).Hash -ne (Get-FileHash "$run/calibration/$($_.Name)" -ErrorAction Stop).Hash) { throw $_.Name }
}
$lock
```

核对校准退出码、输出摘要与四个操作点。四张校准表须逐份匹配，包括 selected_thresholds.csv 中的四个阈值选择结果。独立准备 ../test.json，沿用相同运行标识和三个摘要，stage 改为 test，增加 selection_lock_sha256（值为上述审核后的 $lock），由本人重新审批、填写时间。文件声明不提供数字签名。

```powershell
& $py -B formal_test.py --plan $plan --run-id $id --approval ../test.json --selection-lock-sha256 $lock
```

成功且完成封存后，再单独运行只读审计。

```powershell
& $py -B audit.py --plan $plan --run-id $id
$results = @(Get-ChildItem published/results/*.csv)
if ($results.Count -ne 6) { throw 'Expected six test tables' }
$results | ForEach-Object {
  if ((Get-FileHash $_.FullName).Hash -ne (Get-FileHash "$run/results/$($_.Name)" -ErrorAction Stop).Hash) { throw $_.Name }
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

## 失败处理

如果摘要不符，先确认检出版本与换行符，禁止在验证时更新基准。Python 版本必须精确至 3.14.2。安装依赖后可用 pip check 查看冲突。正式阶段中断时保留现场，检查首次失败和种子占用，不删除 .seed_usage，不更换 run_id 规避保护。路径相关的旧验证命令记录的是当时私有目录的相对位置，不能直接当作公开克隆的输入。
