# Scientific Environment 与请求上下文

基准是 `7ca124d7de34b9d858ab5e57c286cb668cc65249`。保留现有 decide/apply 图和 Scientific Prompt V0.3。

Biomni 将工具、软件和数据供给与 Agent 的执行职责分开。本轮沿用该划分，利用本地描述生成建议。建议不改变可选工具，也不会发起模型请求。[Biomni 设计说明](https://pmc.ncbi.nlm.nih.gov/articles/PMC12157518/)

### 调用关系

- 原先由 `workflow.decide` 直接读取 Memory，构建能力目录、执行摘要和请求预算，再委托模型网关。
- 现在由 `workflow.decide` 将当前状态交给 `ResearchContext`。后者从 Memory 组装来源和上下文，并向 `ScientificEnvironment` 获取目录及建议。请求估算与网关共用 Prompt 和消息构建函数。原有 `workflow.apply` 继续分派工具并持久化结果。

RRuntime 在现有初始化 cell 读取安装包的名称、版本和 Title。只推荐启动时发现的包，完整列表由 R 按需查询。Skill 在请求时加载说明，并区分参考资源和独立脚本。三个既有脚本依赖 CLI 参数、重新加载输入且可能调用 `quit()`，所以保留为可读参考。它们没有被接入持久 Kernel 的执行入口。

恢复协议继续兼容 `diagnose`、`validate`、`resume` 和 `abandon_recovery`。工作流仅在重复错误进入局部恢复后提供简短诊断选项。恢复上限仍归档局部状态并回到研究循环。环境和文档记录可按类型在 SQLite Memory 查询，可用 `X` 引用获取实际输出。

### 验证

```bash
python -m unittest discover -s v2_tests -q
JUPYTER_PATH=/home/giselle/miniconda3/envs/CellVoyager/share/jupyter \
  BDA_TEST_R_KERNEL=biodiscovery_r BDA_TEST_ISOLATED=1 python -m unittest \
  v2_tests.test_capabilities v2_tests.test_cli_integration.ReviewedLifecycleIntegration \
  v2_tests.test_cli_integration.InitialObservationIntegration \
  v2_tests.test_cli_integration.IsolatedCliTest.test_repair_transcript_and_nonstandard_result_reach_critic \
  v2_tests.test_irkernel -v
git diff --check
```

默认套件通过 44 项、跳过 28 项。启用真实 R 和隔离后，另通过其中 22 项，含使用合成数据的 100 次离线模型请求。新增测试覆盖资源索引、Skill 禁用、推荐出错回退、预算计数、图像预算、成对裁剪及文档回查。两项缺少本地历史归档，另四项涉及真实 COVID 数据，本轮未运行。

本地筛选依赖词汇匹配，跨语言和同义表达可能降低召回。包索引反映启动时发现的安装元数据，包能否成功加载和调用以 R 的实际反馈为准。Token 和每张图像的开销仍是本地估算。未调用真实模型服务或执行完整 Benchmark。

### SE-03 未验证事项

合成示例的 Seurat 和 scuttle 聚合计数按组对齐后相同。本地 `SingleCellExperiment` 构造时出现可复现的 R `stack imbalance` 警告，原因未确定。scuttle 1.24.0 手册所指向的 `scrapper::aggregateAcrossCells.se()` 只核对了文档，尚未实际运行。SE-05A 保留这两项记录，未扩大范围排查。

### SE 系列发布验收

以 `dev` 的 `7ca124d7de34b9d858ab5e57c286cb668cc65249` 为比较基准。Research Prompt V0.3 字节一致，CLI 参数定义一致，`git diff --check` 通过。检查范围为 13 个已跟踪修改文件和 12 个新增文件，包含两个软件文档场景的研究配置示例。未运行示例中的真实数据场景。

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s v2_tests -v
JUPYTER_PATH=/home/giselle/miniconda3/envs/CellVoyager/share/jupyter \
  BDA_TEST_R_KERNEL=biodiscovery_r BDA_TEST_ISOLATED=1 PYTHONDONTWRITEBYTECODE=1 python -m unittest \
  v2_tests.test_capabilities.CapabilityIntegration v2_tests.test_cli_integration.ReviewedLifecycleIntegration \
  v2_tests.test_cli_integration.InitialObservationIntegration \
  v2_tests.test_cli_integration.IsolatedCliTest.test_repair_transcript_and_nonstandard_result_reach_critic \
  v2_tests.test_irkernel.RIntegration -v
```

默认套件 56 项通过、0 项失败、28 项跳过。真实 IRkernel 合成套件 22 项通过、0 项失败、0 项跳过，补齐了默认套件中的 22 项跳过用例。其余 6 项涉及真实 COVID-19 数据或缺失的历史归档。100 轮离线模型替身循环通过，覆盖实际文档读取与回查、预算和成对上下文裁剪、早期证据回查、Notebook、错误恢复以及收敛。

达到作为新稳定工程基准的条件。本轮未发现需要修复的代码回归，工作树保留未提交状态。SE-03 的警告与接口验证缺口继续保留。资源筛选的语义召回受本地描述和词汇匹配限制，Critic 的科学判断及主张覆盖取决于实际模型。真实科研质量与 Token 效率的改善仍未验证。
