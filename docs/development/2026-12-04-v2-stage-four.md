# V2 阶段四 · 工程联合验收与真实实验准备

基准为 `f03548c`。本次完成工程联合验收。真实模型实验由用户另行启动。

## 验收发现

- 基线的 `ReleaseCheck` 会把本地设计中已获准发送的疾病名、组织名、细胞类型、基因和对比分组当作不可外发值。`design.public_labels` 现在可显式声明这些标签。它只影响隐式设计值和对比标签的完整匹配。隐私标识、凭据、barcode 及可识别的原始行和矩阵检查保留。离线 SDK 用例在真实 R 文本和 CSV 分页中收到获准标签，并确认首轮上下文没有自动发送列表。
- 基线把上一个 cell 留下的文件归档为本次产物。新用例在基线上得到 5 条证据，其中 3 条来自旧文件。修复后，控制器比较每个声明文件在 cell 执行前后的 SHA-256。测试只登记实际新建和更新的 2 个产物，核对各自的执行 ID、Notebook cell ID、内容和哈希。只读旧文件、重写相同字节和声明失败 cell 遗留的文件均不产生新证据。需要保存内容相同的独立文件时，可用本次 cell 的新文件名。
- 文件检查能核对声明路径在 cell 执行前后的字节变化。它无法判定新文件是否复制自旧结果，或内容是否由后台写入。判断产物的科研来源仍需核对 R 代码。外发检查属于启发式扫描，未知标识、变形数据、伪装成汇总表的原始记录和 PNG 中的文字仍需由用户审查。

## 联合测试

```bash
/tmp/bda-v2-dev-env/bin/python -m unittest -v \
  v2_tests.test_workflow v2_tests.test_cli_integration.CliIntegration \
  v2_tests.test_cli_integration.LaunchFailureIntegration v1_tests.test_memory
```

```bash
export JUPYTER_PATH=/tmp/bda-initial-observation-kernels
export BDA_TEST_R_KERNEL=bda_observation_r
export BDA_TEST_ISOLATED=1
export BDA_BWRAP=/home/giselle/miniconda3/envs/AIDD/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/codex-resources/bwrap
/tmp/bda-v2-dev-env/bin/python -m unittest -v \
  v2_tests.test_cli_integration.ReviewedLifecycleIntegration \
  v2_tests.test_cli_integration.InitialObservationIntegration \
  v2_tests.test_irkernel v2_tests.test_cli_integration.IsolatedCliTest
```

离线与 V1 Memory 兼容组 21 项通过。真实 IRkernel 组 16 项通过，其中 reviewed 8 项、可选观察 3 项、trusted 4 项、isolated 1 项。共 37 项通过，0 项失败，0 项跳过。本地 R 测试需要 Jupyter 套接字与 systemd 用户总线。覆盖首轮直接用 `obj` 和 `design`、持久变量、原生工具协议、隐私及审批、跨轮记忆与旧证据、篡改拒绝、Critic 退回、预算预留、Notebook 重放及 Kernel 清理。isolated 回归核对输入和设计只读、普通错误后继续、真实 PNG 和输出续读。

真实模型自主选择、研究数据上的科学有效性、供应商可用性和计费、真实文献查询及完整 Benchmark 均未验证。独立科研判断采用既有评估原则。 [EVALUATION.md](../EVALUATION.md)

## 真实模型实验启动

使用用户选定的公开或获准、已去标识化的 Seurat RDS。研究 JSON 只写研究方向、已有背景、用户已知的设计和约束。预期结果、预置分析顺序和独立评审答案留在运行输入之外。将下列占位内容改为本次实验的实际信息。

```json
{
  "goal": "<本次研究方向>",
  "background": "<可交给所选模型服务的背景>",
  "constraints": "仅输出获准外发的去标识化汇总结果和图像。按实际研究设计判断实验单位，记录证据及局限。",
  "design": {
    "public_labels": [],
    "private_identifiers": []
  }
}
```

设计明确时，可填写 `unit_field`、`group_field`、`batch_field` 对应的元数据列名，`reference`、`target` 对应的分组值，以及布尔字段 `independent_units`、`paired`。未知字段省略。任意其他合法设计声明仍可在本地 R 的 `design` 中访问。`public_labels` 只填获准发送的完整标签字符串。`private_identifiers` 中长度至少为 4 的字符串会用于本地检查。完整设计与含私密信息的本地输出须限制访问。

### 模型与 Kernel

- 在仓库根目录用进程环境或本地 `.env` 设置 `ANTHROPIC_MODEL` 和 `ANTHROPIC_BASE_URL`。凭据使用 `ANTHROPIC_API_KEY`，或以 `ANTHROPIC_AUTH_TOKEN` 作为回退。所选接口须兼容 Anthropic Messages 和原生工具调用。仅在该服务支持 `output_config.effort` 时设置可选的 `BDA_MODEL_EFFORT`。模型调用预算范围为 3 至 64，默认 12。每次请求设置 2,400 个输出 token 的上限。实际费用由模型服务计算。
- 用 `"$BDA_PYTHON" -m biodiscovery.agent --help` 核对当前 CLI。用 `"$BDA_PYTHON" -m jupyter kernelspec list` 核对 Kernel，必要时设置 `JUPYTER_PATH`。R kernelspec 需要绝对路径的可执行文件和 R language，`env` 为空且没有自定义 provisioner。R 环境需有 `IRkernel`、`SeuratObject`、`jsonlite` 和输入对象所需包。工程测试已核对 `bda_observation_r` 使用 `/tmp/bda-seurat-r/bin/R`，版本为 R 4.5.3、IRkernel 1.3.2、SeuratObject 5.4.0、jsonlite 2.0.0。
- RDS 默认使用 Linux isolated 模式。需要独立 Conda R 前缀、可用的 Bubblewrap、systemd 用户会话及生效的 cgroup 限制。数据应在 Conda 前缀之外。`BDA_BWRAP` 可指向已核验的可执行文件。只有用户愿意逐 cell 审批本机权限执行时才选择 reviewed。`trusted` 仅支持固定元数据操作，H5AD 入口使用此模式。

### 用户执行的命令

在仓库根目录设置 `BDA_PYTHON` 为可用 Python 可执行文件，`BDA_INPUT` 为已授权的 RDS，`BDA_RUN` 为尚不存在的运行目录，`BDA_RESEARCH` 为实际研究 JSON，另填写 `BDA_KERNEL`、`BDA_BUDGET` 和内存上限 `BDA_MEMORY_MB`。

```bash
time "$BDA_PYTHON" -m biodiscovery.agent "$BDA_INPUT" "$BDA_RUN" \
  --research "$BDA_RESEARCH" --kernel "$BDA_KERNEL" --mode isolated \
  --budget "$BDA_BUDGET" --memory-mb "$BDA_MEMORY_MB" --use-configured-model
```

命令中的 `time` 提供整次运行耗时，可与报告一起保留。可按获准资源设置 `--cpu-seconds`、`--threads`、`--timeout` 和 `--file-mb`。如果用户另行授权向 Europe PMC 发送公共检索词，再加 `--literature`。

### 检查输出

1. 先打开 `research.ipynb`，核对首次行动、实际 R 代码和输出、错误、问题或假设修订，以及是否根据证据调整了行动。查看 Notebook 中的 Kernel、版本及重放路径说明。单元执行耗时可从存在的时间戳估算，整次耗时以命令记录为准。
2. 对读 `report.md` 与 `report.json`。以报告状态、`accepted_proposal` 和 `last_review` 判定是否有经模型评审的结论。用 evidence ID 对到 execution ID、Notebook cell ID、`executions/` 中的脚本及 `artifacts/` 中的原始产物。独立审查实验单位、混杂、效应量、多重检验、结论范围和未解决问题。
3. 用 `workflow.json` 核对输入 SHA-256、模式和预算。用 `usage.json` 核对模型调用数及服务返回的 token 用量。用 `model_turns.jsonl` 和 `tool_calls.jsonl` 检查协议失败、无效操作及往返记录。审批和失败原因可与 Notebook、报告对读。诊断记录、设计和原始输出均保留本地。
