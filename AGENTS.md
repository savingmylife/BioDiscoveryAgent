# BioDiscoveryAgent 开发准则

## 项目目标

BioDiscoveryAgent V2 是用户研究方向引导的单 Agent 科研系统，不是固定生信流水线。用户提供目标、背景、数据、已知设计及约束。自由探索是科研设计的首要原则。模型自主认识数据、提出问题、选择方法、解释真实结果、修正假设和决定何时停止；Controller 只负责执行、权限、预算、状态及真实记录。允许阴性结果、证据不足和放弃假设。不得硬编码候选基因、细胞类型、疾病、通路、分析顺序或强制 Skill。

Python 负责 Agent 工程，R 优先负责生信分析。当前重点为 Seurat/RDS；H5AD 保留既有 trusted 元数据兼容路径，不声称支持完整表达分析。

## 架构与关键契约

自由探索模式基准 `10cb0af`。完整目标设计见 `docs/ARCHITECTURE.md`，当前实施范围和验收见 `docs/ROADMAP.md`。设计目标不等于已经实现。以实际源码和测试为准。

- 保留单 Agent、LangGraph `START → decide → apply → decide / END`、原生 Tool Calling、持久化 IRkernel、Agent Skills、SQLite、nbformat 和执行隔离。完整工具响应可包含多个经校验的行动，按模型给出的顺序串行执行。依赖未知结果或新 ID 时，模型先等待反馈。可恢复的请求失败有限重试并计入预算。Plan 与可选 Critic 是职责，模型可继续科研工具或自主结束。
- 通用 RDS 默认只初始化计算环境、加载 `obj` 与 `design`、进行必要技术检查；不自动生成 metadata、细胞组成、分组等科研摘要。模型自行决定如何观察。`initial_observation.R` 保留为可选参考，不作为启动依赖。允许直接 `execute_r`，不要求先规划或加载 Skill。
- Skill 启动只索引名称与描述，正文及资源按需读取；允许零个 Skill 或自主代码。使用当前 R 会话，不要求重新寻找、读取 RDS 或启动其他 R 进程。
- Context 保留目标、约束、对象绑定、当前问题、实际近期反馈及相关科研发现；完整表达矩阵、metadata 和中间对象留在持久 R Kernel，由模型通过代码操作。大型输出保存在本地，按需分页读取。区分 LangGraph 调度状态、R 内存、SQLite 科研记录，不把检查点当作 Kernel 恢复。
- Notebook 是主要科研审查产物：有效 run 创建后立即生成，增量保存真实代码、结果、错误、明确的研究目的与模型显式解释；不编造推理，不索取隐藏思维链。统一执行 ID、cell、产物和证据引用，提供可配置输入路径与重放说明。
- 模型解释与程序真实记录分离，旧假设与反证保留版本。Critic 可查看既有证据、继续计算或退回分析。模型可提交明确标记的未评审解释；预算耗尽保留现有成果及开放问题。

## 源码导航（基准版本）

根据当前任务直接定位，路径或接口发生变化时以源码为准，并在重要变化时更新导航。无需逐个读取全部文件。

| 路径 | 职责 / 主要入口 |
| --- | --- |
| `biodiscovery/agent.py` | CLI、生命周期、报告；`main`、`run_study` |
| `biodiscovery/v2/workflow.py` | State、`compile_graph`、decide/apply、工具分派、评审及 `verify` |
| `biodiscovery/v2/context.py` | 科研状态的请求视图、来源摘要、整轮裁剪和 Token 估算 |
| `biodiscovery/v2/environment.py` | 根据运行时能力生成资源目录和本地建议，入口在现有工具 |
| `biodiscovery/v2/model.py` | `ConfiguredModel.turn`、Tool Schema、运行时提示词、模型协议 |
| `biodiscovery/v2/runtime.py` | `RRuntime.initialize_study`、`observe_study`、持久 R 执行、H5AD 元数据 |
| `biodiscovery/v2/notebook.py` | `ResearchNotebook`，运行状态、执行 ID、增量 Notebook 与重放说明 |
| `biodiscovery/v2/initial_observation.R` | 现有结构及元数据观察脚本；重构后不默认执行 |
| `biodiscovery/v2/metadata.R` | trusted 元数据 `inspect_design` / `compare_yield` |
| `biodiscovery/v2/skills.py`、`skills/` | `Skills`、索引、方法学知识及资源 |
| `biodiscovery/v2/artifacts.py` | `archive_file`、`view_file`，产物归档与有界读取 |
| `biodiscovery/v2/isolation.py` | `Limits`、`isolated_command`，隔离与资源限制 |
| `biodiscovery/memory.py` | `Memory`，按 run 隔离的版本化 SQLite 科研记录 |
| `biodiscovery/literature.py` | Europe PMC 真实检索 |
| `v2_tests/` | `test_cli_integration.py`、`test_irkernel.py`、`test_workflow.py` |
| `benchmarks/v2/` | 现有元数据基准及确定性驱动，不代表真实模型科研能力 |
| `example/` | 研究配置示例，不作为固定科研逻辑 |

V1 历史实现及 `v1_tests/` 保留；非共享接口改动或用户明确要求不读、不改。`outputs/` 是运行记录和产物，不是源码，不默认扫描。现有 CLI：`python -m biodiscovery.agent DATASET NEW_RUN --research RESEARCH.json --kernel KERNEL --use-configured-model`。

## 科研、安全与复现边界

- 核对实验单位、重复/配对、混杂、assay/layer、效应量及多重检验。不将细胞视作独立生物学重复。真实文献来自实际检索；不虚构数值、结果或机制。同一数据的不同分析不等于独立验证。
- 原始数据只读，保护用户修改和历史产物。无人值守自由代码必须实际隔离及受资源限制；隔离失败不自动降级。reviewed 是逐 cell 人工审批，不是沙箱；trusted 只执行固定可信计算。
- 启动时告知用户，已授权的研究数据及结果可能发送给配置的模型服务。授权范围内可查询表达矩阵、细胞或供者记录、统计和图像。数据授权由调用者核对，默认路径不以科研字段或标签识别授权。Kernel 不接收 API 凭据，限制访问输入以外的用户文件。不擅自安装、改变环境或扩大数据及费用授权。
- 真实代码、输出、环境和来源可追溯；普通 R 错误可能留下部分状态，超时/崩溃不盲目重试。Hash 一致和 Critic 通过不是科学事实验证。

## 当前重构纪律

本轮用户已同意较大范围的 V2 核心重构，允许按照 ROADMAP 当前阶段必要的跨模块修改、接口调整和冗余逻辑删除。不得将此解释为无限制优化或一次执行整个路线。每次用户任务及当前阶段是实施边界。

1. 开始时检查 Git 状态，读取当前阶段及必要架构章节，通过导航定位相关源码、调用方和测试。禁止默认通读全部代码、全部 Skill、全部历史文档和大型运行日志。
2. 保留既定技术选型，直接解决目标契约问题；必要时简化、合并实现，不因追求抽象形式增加无关模块或依赖。发现无关问题只报告，不自行扩大任务。
3. 精确搜索、局部读取、有界输出；不重复执行无新增信息价值的命令，不默认启动子 Agent。优先复用已验证环境，不擅自重建。
4. 执行能证明当前阶段行为的针对性离线及真实 R 测试；接口变更补充相关回归。未经用户授权不运行真实模型实验、完整 Benchmark 或高成本真实数据分析。不虚构通过、把跳过算作通过或把 fixture 通过当成科研能力已验证。
5. 达到当前阶段验收标准即停止。报告实际修改、涉及文件、测试命令与结果、未验证事项及阻塞。遇到反复失败、预算不足或必须改变权限/目标时停止报告，不自行扩大范围。重要阶段完成才更新简洁开发记录。不擅自提交、推送、删除历史产物或重写 Git 历史。

## 按需文档

- `docs/ARCHITECTURE.md`：§2 模块职责、§3 生命周期与循环、§4 工具/上下文/预算、§5 Runtime 与安全、§6 Skill、§7 记忆与证据、§8 Notebook、§9 Critic、§10 兼容与验收。
- `docs/ROADMAP.md`：当前工程阶段、实施范围和验收标准。不是自动执行的待办清单。
- `docs/EVALUATION.md`：独立科研评价原则；涉及评估时读取。
- `docs/development/`：仅在需要追溯特定历史决策、环境或运行时读取对应文件。

当前重构不引入多 Agent、向量数据库、知识图谱、自动 Skill 修改、完整跨进程恢复、Python 自由执行或全面开放式科研发现。用户最新明确决策优先于旧设计与历史记录。
