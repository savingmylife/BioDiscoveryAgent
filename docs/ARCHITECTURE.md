# BioDiscoveryAgent V0 核心架构

> 自主科研重构以 `10cb0af` 为基准。行为和验收范围以源码、测试及真实运行记录为准。

## 1. 项目定位与设计边界

在用户选定的研究方向和数据授权范围内，自由探索是首要科研设计原则。BioDiscoveryAgent 是由用户研究方向引导的自主科研 Agent，不是固定生信分析流水线。用户提供数据、目标、背景、已知实验设计及约束；模型自主决定需要观察什么、提出何种科学问题、选择分析方法、解释结果、修正假设及何时停止。Controller 不代替模型作出科研决策；实际计算与文献证据约束结论。

本轮目标是让模型能够基于真实单细胞数据完成连续的科研活动，并留下可审查、可追溯、具备明确重放条件的 Notebook 和报告。允许阴性结果、证据不足、放弃假设和部分完成；不以获得显著结果作为成功标准。

技术选型：单 Agent、LangGraph StateGraph、原生 Tool Calling、持久化 IRkernel、Agent Skills、SQLite 和 nbformat。Python 负责工程调度，R 优先负责生信计算。优先实现 Seurat/RDS 通用分析；现有 H5AD trusted 元数据路径保留兼容，不将其描述为完整表达分析能力。Python 自由计算、空间及多组学通用支持、多数据集自主发现不属于本轮目标。

不预设疾病、细胞类型、基因、通路、假设数量、分析步骤或必用 Skill。不引入多 Agent、向量数据库、知识图谱、新的 Agent 框架或自动修改 Skill。

## 2. 总体架构与模块职责

```mermaid
flowchart TD
    U[Research input: goal, background, data, design] --> I[Initialize run and R session]
    I --> D[decide: model selects an action]
    D --> A[apply: validate and dispatch]
    A --> T[Runtime / Skills / Literature / Memory]
    T --> O[Actual observation or error]
    O --> S[Update state, evidence and research notes]
    S --> D
    A -->|finish proposal| C[Critic phase: inspect evidence and review]
    C -->|reanalyze| D
    C -->|accepted| F[Finalize report]
    A -->|budget / error / approval| F
    I -.-> N[Notebook and execution records]
    A -.-> N
    S -.-> N
    F -.-> N
```

图表示逻辑数据流，不要求每个方框对应独立 LangGraph 节点。实际主图继续使用 `START → decide → apply → decide / END`；科研规划和 Critic 是职责及状态，不另建模型执行循环。Notebook 贯穿整个 run，不是最后才生成的报告附件。

| 模块 | 目标职责 | 现有主要位置 |
| --- | --- | --- |
| CLI / Lifecycle | 校验输入、创建 run、启动 Runtime、运行图、统一结束状态与资源释放 | `biodiscovery/agent.py` |
| Controller / Graph | 管理工具权限、状态、预算、调用和结果路由；不决定科研方法 | `biodiscovery/core/workflow.py` |
| Research Context | 构建请求视图、整理科研记录、成对裁剪交互并估算模型输入 | `biodiscovery/core/context.py` |
| Scientific Environment | 提供已注册工具、R 软件索引、Skill 与数据资源入口 | `biodiscovery/core/environment.py` |
| Model Gateway | 模型配置、单轮请求、工具 schema、响应解析、使用量和诊断日志 | `biodiscovery/core/model.py` |
| Runtime | 持久化 R 会话、实际代码执行、捕获输出、错误和文件；不自动开展科研分析 | `biodiscovery/core/runtime.py` |
| Notebook | 记录真实执行、显式科研决策和结果解释，增量持久化 | `biodiscovery/core/notebook.py` |
| Skill | 索引、按需加载专业知识及资源 | `biodiscovery/core/skills.py`、`skills/` |
| Artifacts / Evidence | 保存真实产物、有界读取、来源及完整性核验 | `biodiscovery/core/artifacts.py`、`workflow.py` 中的 `verify` |
| Scientific Memory | 保存可检索、可修订的科研问题、发现、解释、假设和反证 | `biodiscovery/memory.py` |
| Literature | 经授权检索真实书目 | `biodiscovery/literature.py` |
| Isolation | 管理权限与计算资源边界 | `biodiscovery/core/isolation.py` |
| Critic / Report | 依据实际证据评审，保留研究局限及终止原因 | `workflow.py`、`agent.py` |

模块职责优先于目录形式。按任务范围调整模块，复用现有实现。

## 3. 运行生命周期与自主科研循环

### 3.1 初始化

接收现有 CLI 的 DATASET、NEW_RUN、research JSON、kernel、预算、执行模式和显式权限。检查输入可读、格式、研究目标、目录冲突、模型配置及安全执行条件。新建 run，记录 manifest（输入指纹、完整本地研究配置、环境、预算及权限）并立即创建合法的 `research.ipynb`，在启动 Kernel 或发起模型请求之前保存研究目标与初始状态。配置校验不通过且尚未创建 run 的情况不承诺产物。

通用 RDS 路径启动一个 R Kernel，加载 `obj` 和 `design`，验证对象类型、记录实际环境及随机种子。必要技术检查不属于科研分析。数据在整个 run 中保持同一会话，变量跨 cell 持续存在。

RDS 初始化加载对象和设计。模型通过当前会话按需查询 metadata、细胞组成与表达。trusted 模式提供有限的元数据工具。

第一轮模型请求包含用户授权提供给模型的研究目标、背景、约束、已知设计声明（不含私密原始标识）、运行时类型、`obj` / `design` 访问说明、可用工具、能力索引和剩余预算。R 会话启动后提供简短的版本、平台和进程资源摘要，对象绑定说明不依赖预生成数据摘要。

### 3.2 动态循环

1. `decide` 向模型提供目标、当前科研状态、真实观察和剩余预算，接收完整的工具响应。
2. `apply` 依次校验并执行工具调用，保存每项结果或失败原因。普通错误后只继续明确独立且与当前运行状态相容的操作。
3. 更新状态及证据索引。结构化说明写入科研记忆，模型通过 Markdown 工具撰写 Notebook 正文，两类记录均可关联既有证据。将有界工具反馈与当前状态传回模型。
4. 模型自行决定继续观察、分析、修正代码、使用 Skill、修订问题、检索文献、寻求人工信息或提交结论。

以上为软件循环，不是固定科研步骤。第一轮可直接 `execute_r`，也可加载 Skill、提出问题等；允许零个 Skill、没有预先登记问题的探索或分析。科学问题及正式检验尽可能关联，但不得以未创建问题 ID 为由禁止实际数据观察或合理分析。不得自动执行某个疾病、数据集或基因的固定操作。

### 3.3 停止与失败

保留 `COMPLETED`、`PARTIAL`、`INSUFFICIENT_DATA`、`BUDGET_EXHAUSTED`、`HUMAN_REQUIRED`、`FAILED` 等状态语义及现有兼容的报告字段。无显著差异不是技术失败，不能将未观察到差异解释为总体等效。模型接口失败、审批拒绝、超时或 Kernel 死亡应保存已完成记录和真实原因。普通 R 错误可以由模型修改代码后继续；必须告知会话可能已有部分赋值。超时及不确定执行状态不自动重跑。所有已建立 run 的正常或可捕获失败退出路径均尽量写出 Notebook、报告和状态，并释放资源；断电/SIGKILL 不保证最终写入，已完成的增量记录应保留。

## 4. 模型接口、工具及上下文

### 4.1 工具契约

使用原生 Tool Calling。模型可在同一响应中按依赖顺序提交多个调用，持久 R 会话按该顺序串行执行。若后续参数依赖先前工具产生的 ID 或观察，模型应先等待反馈。截断或结构无效的响应不进入执行。

| 工具 | 主要输入 | 行为 |
| --- | --- | --- |
| `execute_r` | `code`、`purpose`，可选 `files`、`question_id` 和 `recovery` | 在当前会话运行 R，返回有界文本、图像、错误、执行引用和产物索引 |
| `abandon_recovery` | 失败的 `execution_id`、`reason` | 为失败分析记录放弃原因 |
| `load_skill` | `name` | 加载指定 Skill 正文/资源目录，不执行脚本 |
| `read_skill_resource` | `name`, `path`, `offset` | 安全、有界读取已加载 Skill 的脚本或参考资料 |
| `read_artifact` | `evidence_id`, `name`（文件名或产物 ID）, `offset`, `limit`, `columns` | 从登记产物读取有限行列、文本或实际图像，并返回来源引用 |
| `read_execution_output` | `execution_id`, `offset`, 可选 `format` | 按字符查询执行记录，包括普通失败的输出。完整 MIME 保存在本地 |
| `write_markdown` | `markdown`，可选 `evidence_ids` | 在研究轮追加模型撰写的 Markdown。校验所引证据的归属和完整性 |
| `read_notebook` | 可选 `cell_id`、`offset`、`limit` | 分页读取当前 Notebook 的单元目录或指定单元源文本。实际输出通过现有输出工具查询 |
| `set_question` | `operation`、问题、理由、状态、问题 ID（更新时必填） | 用 `create` 创建，用 `update` 和原 ID 修订科学问题，不触发固定分析 |
| `read_memory` | 可选 `record_id`, `version`, `question_id`, `kind`, `query`, `offset`, `limit` | 查询当前 run 的科研记录。按 ID 默认返回修订历史，否则取各记录的最新版本。分页返回摘要、来源和下一偏移 |
| `write_research_notes` | `notes` | 独立记录或修订科研笔记，使用同一套证据校验和版本记录 |
| `search_literature` | `query`，可选 `limit`、`database`、`cursor` | 检索已授权的公开主题。未指定库时优先 PubMed，服务不可用时可尝试 Europe PMC、Semantic Scholar |
| `read_paper` | `paper_id`，可选 `offset`、`limit` | 从本次运行的归档读取单篇书目、摘要分页、检索来源与页级证据引用 |
| `propose_finish` | 状态、结果类别、解释、局限、证据 ID、可选 `request_review` | 结束并记录未评审解释，或请求 Critic 评审 |
| `review` | `decision`, `reason` | 接受或要求重新分析，控制器处理预算与状态 |

trusted 路径仅允许既有可信元数据计算（`inspect_design`、`compare_yield`）及适用非计算工具，不提供自由 R 执行。H5AD 维持当前范围。

文献检索使用公开检索词。翻页时复用原查询、页长和返回的 `next_cursor`。游标绑定实际数据库。显式指定数据库的调用和分页调用不自动切换。每个 HTTP 端点最多尝试两次，重试受时间预算、退避上限和 `Retry-After` 约束。不可用的服务进入本次运行的冷却期。检索反馈区分零命中、限流、服务不可用、非法查询、连接和解析错误，保留 PubMed 查询翻译与警告。结构化检索失败沿用批次依赖保护，允许显式标记为独立的工具继续运行。

成功页和零命中页使用 SQLite 检索索引和原始 JSON 归档，缓存以实际数据库、查询、页长和游标为键。`literature_requests.jsonl` 记录 HTTP 尝试、切换、冷却和缓存命中。原始命中数和分页位置在期刊及标题过滤前确定。DOI、PMID 和提供方标识用于关联论文。重复页仍归档且引用已有证据。论文 ID 可通过 `read_paper` 从本地重读摘要，证据 ID 仍标识检索页。独立实验入口为 `python -m scripts.literature_experiment`。

模型可用 `write_research_notes` 独立记录或修订，也可在计划执行的科研行动中附带可选的 `notes`。每条说明包含类型（发现、解释、假设、反证、局限）、简洁文本、可选问题 ID 和支持证据 ID。只引用本次行动之前已存在的证据；无证据的假设明确标记。Controller 验证后存为版本化科研记录。模型按叙事需要自行撰写 Notebook 正文，Controller 不自动复制结构化笔记。

### 4.2 上下文构建

科研请求的 System Prompt 直接使用 `biodiscovery/core/prompts/Prompts.md` 全文。Critic 和 Summary 使用 `phases.md` 中各自的阶段指令。工具接口说明随 Schema 声明，运行契约和环境信息随请求上下文提供。每次运行在 `prompts/<sha256>.json` 中保存实际使用的静态提示词及工具定义，`model_turns.jsonl` 的请求事件用 `prompt_sha256` 引用它。相同配置共用快照，研究数据、工具结果和 Skill 正文不写入提示词快照。

每轮稳定提供：研究目标/背景/约束、获准发送的设计声明、运行时与对象绑定、工具和剩余预算。动态提供：活跃科研问题、近期实际工具调用及结果、相关科研发现及反证、产物索引、已使用的必要 Skill 内容、待评审提案。保留来源引用。

以有界的近期消息和关键科研记忆替代只按固定历史条数截断。原始结果在本地保存；截断须明确标记并提供继续查询的方式。历史重要发现不因变旧而仅剩 ID；优先保留活跃问题相关的实际数值摘要、解释及其证据引用。已放弃假设保留在记忆中，默认不反复注入。没有足够可信观察时，不合成不存在的发现。

请求容量估算使用与 SDK 共用的消息和 Prompt 构建逻辑，覆盖实际 System Prompt、工具 Schema、短引用投影、历史交互及输出预留。图像用独立额度估算，Base64 不计入文本。超额时按整轮裁剪交互，优先保留反证、关键局限及开放问题。记录省略的科研记录类别和数量，本地原始记录仍可按引用读取。目标、背景、约束及授权声明超出所需空间时停止并说明原因。

公开文本和工具调用保留服务返回的块顺序。历史裁剪以整个响应及其工具结果为单位。每次实际请求在 `model_turns.jsonl` 记录 System Prompt、工具定义、研究状态、Memory 和历史各自的 UTF-8 JSON 字节数，响应的服务端用量可按相同 `turn` 和 `phase` 对照。

### 4.3 预算与协议

`--budget` 设置实际模型请求数（默认 24）。原生 SDK 自动重试关闭，可恢复的截断、协议异常和临时服务错误通过现有 `decide` 节点有限重试。每次尝试计入预算并记录返回用量或未知用量。`max_tokens` 截断后可在配置上限内提高下一次输出预算。无效工具参数通过带调用 ID 的错误反馈让模型修正。无效请求不会执行；同一有效响应的多个工具共享一次模型请求。

`--finalization-budget` 在总预算内预留收尾请求，配置模型默认预留 1 次（总预算至少为 2），可设为 0。有待评审提案时优先给 Critic。无需评审的提案按模型原文写入研究记录。无提案时才使用预留请求综合既有结果。评审或综合失败时，保留已有成果及未完成状态。截断提高的是当前重试的输出上限，正常请求使用各阶段配置的额度。

连续两次普通 R 错误会向模型提供失败的分析目标、执行引用、错误与尝试，并开启最多三轮局部恢复。达到上限后归档尝试和相关开放问题，在同一 R 会话及剩余预算内把决策交回主模型。模型可以继续维修、采用替代方法或转向其他问题。诊断与修复验证各自保留执行记录。显式恢复原分析且获得新的非部分证据时才记录恢复成功。输出超限、参数错误和致命错误分别处理。

## 5. Runtime、数据访问与安全边界

### 5.1 持久化计算

`RRuntime` 的核心职责是启动/关闭 Kernel、设置受控工作区、加载对象、执行代码并返回实际结果。复用 nbclient / IRkernel，不引入第二套执行循环。允许模型使用 R 中可用的函数、变量及已安装包，生成表格、图像、统计结果和派生对象。原始文件只读；派生对象和文件写入当前 run 对应的受控工作区。不要要求模型寻找 RDS、重载数据或新启动 R 进程。

`design` 在 R 内应能访问完整、经过本地校验的用户声明设计 JSON，而不是仅允许固定的二元分组字段。保留既有字段兼容；其他合法声明可包含时间、样本、组织等自定义设计。禁止将凭据或无关秘密混入研究配置；完整本地设计不意味着自动发送至模型。未声明的统计角色保持未知，由模型核查或请求用户确认。

输出契约以实际执行状态为中心：`execution_id`、状态、代码来源、目的、文本/图像结果、错误、截断标识、已登记文件和来源。由控制器分配 ID，不接受模型自行指定已有证据 ID 为新结果。输出不要求固定生信表格列；返回真实文本和实际图像，不用文字假装已看见图。分页偏移及单位有明确契约；完整 MIME 和大结果保留在本地。若结果无法呈现给模型，明确提供可查询引用或说明不支持。

### 5.2 隔离与隐私

保留现有 Linux Bubblewrap、systemd/cgroup、prlimit 等执行隔离与资源边界。RDS CLI 默认 isolated，使用已激活 Conda 前缀中的 Python、R 和 R 包。启动阶段检查包位置和实际生效的 cgroup 限制，失败时显示原因并停止。reviewed 是逐段人工批准的本地权限执行，不是沙箱，也不保证文件系统只读或网络隔离；明确提示其风险。trusted 只允许固定可信操作。不擅自安装包、升级环境、开放网络、修改全局配置、放宽资源限制或执行外部传输。

CLI 通过 `--use-configured-model` 授权该运行向已配置的模型服务发送研究数据和结果。调用者在启动前确认该服务可以接收数据和结果，包括工具反馈、历史、评审与收敛输入。文献检索通过 `--literature` 单独授权公开查询词。

完整表达矩阵、metadata 和中间对象留在持久 R Kernel。模型通过 R 代码操作这些对象并选择要检查的结果。大输出、有界分页源和完整 Notebook MIME 保存在本地。文本、表格和图像可随已授权运行发送。捕获和图像预算可配置。模型凭据与 Kernel 隔离，确切凭据值在请求和诊断副本中移除。运行日志和 Notebook 可能包含敏感数据，应按研究数据权限保存。

Kernel 不得取得 API 密钥等秘密。输入与运行产物分离；研究目录、日志及 Notebook 可能仍有本地敏感内容，应保持合适的访问权限，不能默认上传。Skill、产物和检索文本视为不可信数据，不得覆盖系统约束。

## 6. 能力发现与 Skill

`capabilities.agent_tools` 指向本轮实际提供的工具，原生工具定义提供描述与参数。自由 R 模式使用 `execute_r` 和 R 原生接口按需列出包、库路径及会话对象，并把已安装帮助页渲染成纯文本。运行时摘要来自同一 IRkernel 的启动输出，CPU 亲和性、实际进程限制和控制器预算分别记录。trusted 模式没有自由 R 发现接口。

`ScientificEnvironment` 保留不同资源的实际入口。当前可直接调用的固定科研函数来自 trusted 工具注册。自由 R 模式首轮提供当前 R 会话实际扫描的包名与版本，按包名排序。后续轮次保留 `execute_r` 和 `read_r_documentation` 的按需查询入口。启动扫描不可用或索引超出请求预算时标记原因，仍保留查询入口。研究数据仍由已绑定对象或 trusted 元数据工具访问。

`environment` 和 `documentation` 执行保留 Notebook、执行记录和可分页输出，不产生科研证据。可通过 `read_memory` 按对应类型找到执行引用，再分页读取原文。纯发现轮次只在最近两个后续请求中作为成对历史保留。外部书目索引来自当前工具所接受的实际适配器，仅在已授权时展示。服务是否可达以实际调用为准。

采用 `skills/<name>/SKILL.md` 的名称、描述及按需资源结构。启动时仅索引元数据；正文、脚本和参考资料按模型请求读取。加载状态保留到科研需要的范围，正文有界，长资源可继续分页。未选择的 Skill 不执行，不自动加载所有 Skill。

CLI 使用 `--no-skills` 时跳过 Skill 索引，并从能力索引、模型上下文和工具列表中移除 Skill 入口。运行清单的 `skills_enabled` 记录该设置。加载后的正文、资源读取和具体使用的模型请求可通过现有工具日志追踪。

现有 `dataset-profiling`、`metadata-query`、`expression-query` 的说明适配持久化 `obj` 和 `design`。Skill 加载结果区分方法说明、参考材料和独立脚本。旧命令行脚本读取参数、重新加载 RDS，并可能调用 `quit()`，因此继续作为只读参考。持久会话可使用说明中针对现有绑定的示例。新合规 Skill 应能被索引而不改主循环。

## 7. 科研状态、记忆与证据

### 7.1 状态与存储边界

LangGraph 状态记录运行阶段、当前行动、预算、近期历史、活跃问题/记忆/证据索引、已加载 Skill、待评审提案和停止状态。Graph SQLite 保存调度检查点。Research Memory SQLite 是按 dataset/run 隔离的版本化科研记录；R Kernel 持有实际数据和派生对象。三者职责不同，检查点可读不等于 Kernel 恢复。本轮不承诺跨进程恢复或跨 run 自动记忆。

复用 `Memory.save_memory/read_memory/update_memory/search_memory` 等已有接口，保留现有数据库与记录的兼容性。使用显式状态、修订原因与引用关联；旧假设及反证不可静默覆盖。程序产生的执行与证据记录与模型提出的解释分开保存；模型不得改写原始事实。

### 7.2 统一引用关系

每次真实执行在开始前分配 `execution_id`，记录意图及来源；Notebook 代码 cell metadata、执行脚本、真实输出、文件、内存记录和报告均使用同一执行 ID。可见的计算输出可以登记 `evidence_id`。普通 R 错误前已经产生的输出可按实际范围引用，证据标记 `partial_result`，执行保留 `code_error`。仅有异常或标准错误诊断的执行保留记录。正常退出后的诊断或空表只能支持其实际显示的内容。文献检索也保存可核实书目及来源。

最小执行/证据契约：

- Execution：ID、运行/问题关联、目的、实际代码及 hash、执行顺序、状态、错误、输出索引、Notebook cell ID。
- Artifact：归档路径、名称、大小、类型、hash、来源执行 ID。每个 R cell 对受控目录进行有界扫描，归档支持格式的新建及修改文件，同时接受显式路径。普通错误或输出受限留下的文件标为本地部分产物，保留执行与 Notebook 关联。进程状态不确定的致命错误保留已捕获日志。
- Evidence：ID、观察范围、实际数值/文本摘要、来源执行或文献、产物引用、局限、完整性核验信息。引用先核验存在性与归属。
- Research note：ID、类型、文本、版本、问题关联、证据 ID；标记解释/假设而非已核实事实。

保留现有哈希核验并记录实际执行顺序、前序执行引用及错误状态，使基于中间变量的分析有可追踪来源。无需对每个 R 对象计算哈希或建立完整对象依赖图；不能据此声称程序已核实任意模型主张或对象全部可恢复。记录程序完整性、科学解释和独立验证的区别。数据和结果发生变化时保留版本与限制；同一数据上的多种分析不是独立验证。

SDK 请求里的主标识使用 `Q`（问题）、`X`（执行）、`E`（证据）、`N`（笔记），产物 `A` 限定在所属证据内。工具入口按类型和作用域精确解析，再执行原有归属及完整性检查。SQLite 与本地原始记录保留 UUID。Memory 默认列出少量问题和笔记，分析或证据可按类型查找，完整代码和输出可按引用分页读取。

## 8. Notebook 与科研输出

### 8.1 生命周期

run 目录建立后立即创建合法的 `research.ipynb`，在 metadata 记录运行状态。每次执行与模型写入 Markdown 时增量保存，尽量原子替换；正常错误、超时及可捕获异常保留真实输出、失败标记和已有 cell。即使没有执行 R 代码，也有可审查的运行状态 Notebook（有效 run 已创建的前提下）。用户无需启动 Notebook Server。

记录层应与计算层解耦到足以独立创建、追加 Markdown、关联代码 cell、保存状态的程度；优先复用现有 nbformat/nbclient 对象，不另建执行器。引入 Markdown cell 后，执行编号不得依赖 `len(book.cells)`；使用独立、稳定的执行 ID/编号与实际 Notebook cell 索引，避免脚本错配。

模型决定标题、章节、分析前的科学理由、分析后的解释和最终科学总结。Markdown 与 R 调用可在同一轮按顺序执行。模型只能追加 Markdown，科研代码、真实输出、图像、执行编号和证据标识由程序保存。Notebook 读工具提供有界的单元目录和源文本，Critic 可以读取并参考真实执行与结构化记录。科研指令与分阶段指令的位置见 §4.2。

Notebook 的叙事由模型通过 `write_markdown` 原样写入，模型可自行决定写作时机与结构。执行目的、证据编号、产物和运行状态由 Metadata 记录。独立归档的图片显示在对应代码单元的输出中。公开响应、提案、评审和预算收敛总结保存在既有运行记录中。

### 8.2 重放与环境

保留实际执行代码不篡改。初始化代码使用明确、可配置的数据与设计路径绑定，而不是依赖已经销毁的临时路径。目标实现可通过受控 `BDA_DATASET`、`BDA_DESIGN` 环境变量在 isolated 模式绑定本地输入，在用户重放时指向经指纹核对的输入及本地保存的设计 JSON。Notebook 中记录如何设置这些路径、选择相同 R kernelspec 和包环境、使用新工作目录以及原始数据只读要求。实现可选用等价的简单配置机制，但必须验证实际执行代码可用同一绑定方式重放。

重放应在新目录、匹配环境及适当隔离/人工审核下进行。普通错误 cell、外部资源、随机性及未持久化中间状态可能影响重放，应如实说明；不自动运行任意旧代码或保证所有科研结果逐位一致。记录源数据 hash、种子、环境、包版本、执行顺序及实际验证范围。原始 Notebook 与后续重放记录分别保存，不覆盖。

### 8.3 目录与用户交付

```text
outputs/<run>/
  research.ipynb        # 模型撰写的笔记、真实代码及输出、证据元数据
  report.json           # 机器可读报告
  workflow.json         # 输入指纹、配置、环境及权限
  usage.json            # 实际模型使用量
  design.json           # 目标：用于安全重放的本地设计副本
  executions/           # 实际执行代码
  artifacts/            # 实际表格、图像、输出副本及索引
  memory.sqlite         # 科研记录
  graph.sqlite          # 调度状态
  model_turns.jsonl     # 经脱敏的诊断记录
  tool_calls.jsonl      # 工具反馈记录
```

保留既有输出文件及目录兼容性，只有确有重放需要才增加本地设计副本；不为目录形式复制全部产物。每份报告引用可追溯的真实执行/证据及相关产物，必要时展示未完成结果。输出默认不纳入 Git，原始数据与历史运行目录不覆盖。

## 9. Scientific Critic 与科研质量

Critic 是同一 Agent 的可选职责。Research 通过 `propose_finish` 请求评审后，Critic 可核查既有证据、运行 R 验证、修订问题，并用 `review` 接受当前提案或退回 Research。提案修订在退回后由 Research 提交，获得新的提案 ID。无需评审的结论标记为 `unreviewed_proposal`，当前提案被显式接受后标记为 `accepted_proposal`，未完成评审的提案标记为 `pending_proposal`。

`review` 提交 `claims`，逐项记录提案原文片段、核查证据引用、`supported` / `uncertain` / `unsupported` 和理由。控制器核对原文片段及证据完整性，将记录绑定到当前提案和引用证据。有关键主张未解决或不受支持时退回 Research。无证据、且未提出实质主张的证据不足提案可以用空核查列表接受。主张覆盖和证据与结论是否相符由 Critic 判断。接受表示 Critic 的评审判断，科研结论仍受研究设计、证据和已记录局限约束。

评审关注：科研目标是否真正被回答、实验单位与生物学重复、配对及混杂、assay/layer 及原始 counts 来源、效应量及多重检验、数据泄漏与循环论证、适用范围、反证、替代解释与未验证机制。视觉线索须经适当定量检验。文献必须真实检索且引用范围与实际返回内容一致，不虚构文章或因果关系。

最终报告区分程序核验的真实输出、科学解释、假设和独立证据。模型认可、文件 hash 一致、测试通过均不等同于科学结论正确。没有真实支持证据时不能宣布科研目标已完成。允许证据不足或阴性结论。

## 10. 验收、兼容与实施范围

验证结果区分工程回归、真实 R 计算、真实模型行为和科研评估。

现有 CLI 入口保留：

```bash
python -m biodiscovery.agent DATASET NEW_RUN \
  --research RESEARCH.json --kernel KERNEL --use-configured-model
```

模式、参数与旧报告字段优先兼容。必要接口调整应记录并更新直接调用方。`run_study` 的 Python 默认模式为 trusted，CLI 的 RDS 默认模式为 isolated。保留用户修改、数据和历史运行结果。真实模型、真实研究数据和额外预算需要用户授权。离线测试与合成数据用于验证工程行为。
