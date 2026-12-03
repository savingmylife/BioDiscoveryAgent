# BioDiscoveryAgent — 开发准则

## 项目目标

BioDiscoveryAgent V2 是由用户研究方向引导的单 Agent 科研系统，不是固定生信流水线。用户提供数据、研究目标、背景和已知实验设计；模型观察实际数据，自主选择问题和分析方法，根据新证据调整研究方向并形成可复现结论。Python 负责 Agent 工程，R 优先负责生信分析。优先支持 Seurat/RDS，保留 H5AD 兼容入口。

不预设疾病、候选基因、细胞类型、通路、分析顺序或假设数量；允许阴性结果、证据不足和放弃假设。不将工程测试通过视为科研发现能力已验证。

## 当前架构与数据流

- `agent.py` 创建独立 run，接收研究配置、数据、模型、计算预算及执行模式，初始化 Memory 和 RRuntime，编译并运行图，最后生成报告。
- LangGraph 的实际图为 `START → decide → apply → decide / END`。`decide` 构造上下文并请求模型；`apply` 校验和执行工具、登记观察与证据、更新状态。Plan、ReAct/CodeAct、Critic 是运行职责，不要求各自成为独立节点。模型决定科研行动，Controller 管理执行、权限和状态；禁止嵌套模型工具循环。
- 通用 RDS 模式在持久 IRkernel 中预先加载 Seurat 对象 `obj` 和设计列表 `design`，执行 `initial_observation.R`，将结构摘要送入模型上下文。后续使用同一 Kernel，模型直接操作已有对象，不应重新寻找数据文件或启动其他 R 进程。
- Skill 启动只提供名称和描述，模型按需加载正文及资源；允许零个 Skill 或自由生成代码。Skill 是方法学指导和可选资源，不是固定计算接口。独立 Rscript 示例不能覆盖持久 Kernel 的对象约定。
- R 计算返回真实数值、文本、错误、表格和图像；完整输出留在本地，模型按需读取有界结果。执行脚本、Notebook、产物和引用应可追溯。
- `propose_finish` 提交结论，`review` 接受或要求重新分析；预算不足时保留部分结果，不自动通过评审。LangGraph 状态、R 内存、SQLite 科研记忆相互分离，图检查点不代表 R 内存可恢复。

## 源码导航

以下路径以 dev 提交 `1d36b4c` 为基准。只需阅读与当前任务相关的实现；若导航过时，以实际源码为准，涉及模块入口变化时同步更新相应导航行。

| 路径（相对项目根目录） | 职责 / 主要入口 |
| --- | --- |
| `biodiscovery/agent.py` | CLI、研究配置、运行初始化与报告；`main`、`run_study` |
| `biodiscovery/v2/workflow.py` | `State`、`compile_graph`、`decide` / `apply`、模型上下文、工具调度、评审及 `verify` |
| `biodiscovery/v2/model.py` | `ConfiguredModel.turn`、工具 schema、运行时提示词、模型协议与诊断日志 |
| `biodiscovery/v2/runtime.py` | `RRuntime`、`initialize_study`、`execute`、`observe`、IRkernel、Notebook、H5AD 元数据导出 |
| `biodiscovery/v2/initial_observation.R` | 已加载 Seurat 对象的结构、assay/layer、metadata 字段、降维信息 |
| `biodiscovery/v2/metadata.R` | trusted 模式的 `inspect_design`、`compare_yield`；仅元数据 |
| `biodiscovery/v2/skills.py` | `Skills`：发现、索引、正文及资源读取 |
| `biodiscovery/v2/artifacts.py` | `archive_file`、`view_file`：产物归档、有界表格/文本读取及 PNG |
| `biodiscovery/v2/isolation.py` | `Limits`、`isolated_command`：Kernel 隔离与计算资源限制 |
| `biodiscovery/memory.py` | `Memory`：按 run 隔离的 SQLite 版本化记录 |
| `biodiscovery/literature.py` | Europe PMC 文献检索 |
| `skills/` | 科研 Agent 的方法学知识与可选资源，非 Codex 全局指令 |
| `v2_tests/` | `test_workflow.py`（调度/模型接口）、`test_irkernel.py`（真实 R）、`test_cli_integration.py`（CLI/隔离/Skill） |
| `benchmarks/v2/` | 元数据描述性基准与确定性测试驱动，不代表真实模型科研能力 |
| `example/` | 用户研究配置示例 |

V1 的 `discovery_v1.py`、`v1_pipeline.py`、`v1_model.py`、`global_discovery.py` 等是历史实现；除共享依赖或用户明确要求外，不读、不改、不迁移。V1 测试位于 `v1_tests/`。`outputs/` 为本地运行记录与产物，不是源码，不默认扫描。

## 运行接口与当前阶段

V2 CLI：`python -m biodiscovery.agent DATASET NEW_RUN --research RESEARCH.json --kernel KERNEL --use-configured-model`。研究 JSON 支持 `goal`、`background`、`constraints`、`design`。沿用现有模型环境变量和 `requirements-v2.txt`，不硬编码模型、凭据、服务器路径或示例数据字段。

CLI 的 RDS 默认 isolated，可显式选 reviewed（逐 cell 审批）；trusted 仅允许预设元数据计算，H5AD 当前走该路径。Python `run_study` 的默认 mode 仍是 trusted。默认限制为 12 次模型调用（含规划、Skill、计算、评审等），具体运行预算由用户指定；保留结束提案与评审的机会。`--literature` 显式开启文献检索。每次使用新 run 目录。

当前已具备通用 R 执行和工具反馈的工程基础。首要未验证能力是实际模型从已加载对象取得真实生物学观察，并据此开展后续分析。优先解决数据访问、Skill 与持久 Kernel 的适配、真实结果反馈和研究决策问题；不因现有 Skill 不足而强制改变主循环。不默认扩大为架构重构、恢复系统、完整 Benchmark 或增加框架。真实模型实验必须获用户授权。当前事实以代码及实际记录为准，不将设计目标当作已实现功能。

## 不可破坏的科研与安全边界

- 统计推断以独立实验单位为依据；核对 assay/layer、重复/配对、混杂、效应量及多重检验。无生物学重复时限制推断，不将同一数据的不同分析视为独立验证。
- 原始数据只读，保护历史产物及用户修改。自由代码无人值守执行必须具备实际隔离和资源限制；隔离失败不得自动降级为无审批执行。reviewed 不等同于安全沙箱。
- 不向 Kernel 暴露秘密，不向模型发送可识别患者信息、完整矩阵或未经授权的数据。真实文献来自实际检索。日志脱敏不等同于发送前隐私校验。
- 区分真实输出及其完整性核验、科学事实、解释、假设、独立验证。哈希一致和 Critic 通过都不能证明科研结论正确；保留反证和限制，不虚构运行结果或引用。
- 记录实际代码、参数、环境和结果；超时、崩溃或状态不确定时不得盲目重跑有副作用的代码。不得擅自安装/升级软件、修改全局环境、联网传输研究数据或启动高成本实验。

## Codex 开发方式

1. 当前用户任务是本次工作的边界。根据上述导航定位相关入口，核实必要接口与 Git 工作状态；不要求预先遍历项目或阅读全部文档。需要时扩大到实际调用方、依赖和相关测试。
2. 保留既定架构和公共接口，优先复用现有实现，完成最小可靠修改。发现无关技术债或潜在架构问题时可简述，但不自动处理。用户明确要求全面审查或重构时才扩大范围。
3. 使用精确搜索和局部读取，限制命令输出。不要默认读取大型 Notebook、JSONL、数据或历史运行目录；诊断时按具体 run、错误或执行编号读取必要片段。不重复执行没有新增信息价值的操作；不默认开启子 Agent。
4. 运行能证明本次修改的针对性测试；涉及公共接口时补充必要集成/回归检查。不默认运行全套测试、完整 Benchmark 或真实模型实验。失败时针对根因修改；相同失败反复出现、预算/权限不足或必须改变任务目标时停止并报告。
5. 达到验收标准即结束。简洁报告改动、涉及文件、验证命令及结果、未解决的问题；未运行的验证明确说明。只有重要设计变化、阶段交付或用户要求才更新开发记录。不擅自提交、推送、删除历史产物或重写 Git 历史。

## 按需文档

- `docs/ARCHITECTURE.md`：§2–3 架构/状态；§4 模型/预算；§5 Runtime/安全；§6 Skill；§7 数据观察；§8 Evidence/Memory；§9 Critic；§10 CLI/报告。只读与任务相关章节。
- `docs/ROADMAP.md`：版本目标和验收范围，不是每次任务的待办清单。
- `docs/EVALUATION.md`：评估方法及独立验收；涉及测试体系时读取。
- `docs/development/`：仅在追查具体历史决策、环境或真实运行时读取相应记录。

用户最新明确决策优先于旧设计与历史记录。V2.0 不引入多 Agent、知识图谱、向量数据库、强化学习、自动 Skill 修改或全面开放式发现，除非用户重新确定项目方向。
