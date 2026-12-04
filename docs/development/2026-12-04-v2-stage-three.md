# V2 阶段三 · 科研记忆、证据与评审

基准为 `16a60ed`。在现有按 run 隔离的 SQLite 上增加科研说明与历史检索。V1 的常用 Memory 接口和表结构保留。LangGraph 继续以一次模型调用处理一个经校验的行动，R 中间状态继续留在同一会话。

## 科研记录与来源

- `read_memory` 可组合记录 ID、版本、科学问题、类别和搜索词。默认每页 4 条，最多 6 条。按 ID 默认按版本倒序读取。其余查询只匹配每条记录的最新版本。响应含 run、记录版本、Notebook 或执行来源，以及以记录数计的 `next_offset`。完整历史保存在 Memory 和 Notebook。
- 科学问题、R 计算、可信元数据工具、文献检索和结束提案可携带最多 3 条可选 `notes`。科研说明有模型署名、问题和证据引用。控制器在执行行动前核验说明中的引用。修订使用原 ID、原类别和修订理由，并追加一个版本及对应的 Notebook cell。无引用的说明标记为 `uncited`。
- 编号、前序执行、代码、Notebook cell、归档文件及证据可相互追溯。成功且有可见输出的 R 执行登记计算证据。普通错误和无可见输出分别保存状态。读取旧产物沿用来源证据 ID。完整性检查覆盖执行对应关系、输入记录、脚本、输出和归档文件。
- 上下文保留带来源的结果摘要、相关科研说明及未解决问题。最近请求的一个 Skill 正文可保留 1,600 字符，随后的三轮内按需提供。正文已经在上轮反馈中出现时省去重复。旧版本、退出的假设和完整正文可按需读取。
- Critic 可复查科研记忆、执行输出与产物，必要时退回同一 R 会话。剩余一次调用时只提供 `review`。接受前会重新核验提案引用的证据。报告保留已接受、待评审或退回分析的提案及其局限。模型评审记录的是本次研究的判断，程序核验的是执行记录和文件完整性。

## 模型请求与本地记录

完整设计只交给本地 R。配置模型自动获得声明的角色名称、对比方向和适用的布尔声明。发送前检查上下文、反馈和文献检索词。R 文本和可读的文本产物先检查完整内容，再截断或分页。文本产物的检查上限为 2 MiB。检查涵盖 `design.private_identifiers` 中显式提供的字符串、其他设计声明中的可匹配字符串、输出中的对比标签、已知凭据和常见标识与 R 矩阵格式。检测命中会以 `HUMAN_REQUIRED` 停止，实际输出仍保存在本地。

诊断日志另行脱敏。配置模型的工具反馈保留受限文本、表格和可获准发送的 PNG。原始 Notebook MIME 留在本地。检查会漏掉未知或变形标识、外观类似汇总表的原始数据及图像中的标签，也可能误拦。运行授权仅适用于获准交给该服务的去标识化数据、汇总输出及图像。

## 验证

```bash
/tmp/bda-v2-dev-env/bin/python -m unittest -q \
  v2_tests.test_workflow v2_tests.test_cli_integration.CliIntegration \
  v2_tests.test_cli_integration.LaunchFailureIntegration v1_tests.test_memory
```

19 项通过。覆盖跨 run 引用、无证据的完成提案、末轮评审、预算用尽后的局限、Skill 按需注入、离线 SDK、外发检查及 V1 Memory 兼容性。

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

14 项通过，其中 reviewed 6 项、可选观察 3 项、trusted 4 项、isolated 1 项。跨轮测试核对三次实际 R 计算、错误后中间状态、旧假设版本、计算与 Notebook 引用、归档 CSV、评审退回及重新计算。完整性测试覆盖提案提交前和评审时的篡改。离线 SDK 回归核对真实请求体及诊断日志，覆盖长输出中的私密值、私密对比标签、barcode、矩阵显示、CSV 和本地 MIME 边界。阶段一、二的回归覆盖只读挂载、真实 PNG、普通错误、超时、清理和 Notebook 重放。

最终两组共 33 项通过，0 项失败，0 项跳过。真实模型科研决策、真实研究数据、外部检索服务和完整 Benchmark 未验证。工作止于阶段三。
