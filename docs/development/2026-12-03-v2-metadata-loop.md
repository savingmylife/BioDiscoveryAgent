# V2 首个可运行闭环 · 2026-12-03

本阶段交付可单独运行的 V2 元数据研究循环。验证问题是在给定实验设计下，两个采集组每个实验单位观察到的细胞数有何差异，以及哪些因素限制解释。这个问题只用于首批评估。运行时从用户提供的研究方向开始，模型选择问题、工具和结束时机。已有计算能力的范围是实验设计检查和采集量描述。

## 阶段 0 · 基线与评估协议

开发起点为 dev 分支的 828dca8。工作树中已有 AGENTS.md 修改、三份 V2 设计文档和旧开发记录删除。通过 Git 读取历史记录。V1 从 H5AD 和固定 Skill 开始，在计算后进入模型循环；直接复用 Reviewer.converse 会引入第二层调度和预算。本次复用其环境配置约定及现有 SQLite Memory 接口，新增独立入口、工具和图状态。V1 源码、依赖文件和历史输出均保留。

先建立四个小型 RDS 案例及独立的结果检查，再接入计算。输入只有合成细胞元数据和同样的方向、设计。测试驱动只接收运行上下文。答案和评分保存在运行器外。基线命令 `python -m unittest discover -s v1_tests -v` 在 CellVoyager 环境中通过 16 项。既有真实模型运行记录仅作历史背景。[评估协议](../../benchmarks/v2/README.md)

## 阶段 1 · 可行性

- Python 3.10.22。CellVoyager 内已有 Anthropic SDK 2.15.0、anndata 0.11.4、jupyter_client 8.10.0、nbclient 0.11.0、nbformat 5.11.1。LangGraph 和 SQLite 组件经许可安装在 /tmp/bda-v2-dev-env 专用 venv，继承 CellVoyager 的已有依赖。LangGraph 1.2.25 与 langgraph-checkpoint-sqlite 3.1.3 的单节点读写探针在重新打开 SQLite 后读回 21。[V2 依赖](../../requirements-v2.txt)
- R 来自 AIDD 的 aidd_r kernelspec，实际可执行文件为 /home/giselle/miniconda3/envs/AIDD/lib/R/bin/R。R 4.3.2、IRkernel 1.3.2、jsonlite 2.0.0。检查了本地 IRkernel::main 与 readRDS 的签名。此环境需要单独准备 SeuratObject 才能验收真实 Seurat S4 对象。
- 开发沙箱禁止绑定本地套接字，直接启动 Jupyter 会得到 PermissionError。获准用宿主本地套接字运行固定合成测试后，两个 R cell 共享的整数由 21 算得 42，输出含真实 PNG，报错以 Notebook error 保存。Jupyter 消息匹配、输出和超时处理复用 nbclient。
- 用实际 SDK 和离线 HTTP transport 检查工具 schema、回复结构、调用 ID、tool_result 和用量。开发中发现该 SDK 使用 httpx2，已按本机接口修订测试。真实服务端对本次请求形状、图像输入和收费的行为待验证。

## 阶段 2 · 执行与证据

每次运行以排他方式新建目录，绑定输入 SHA-256、方向、设计、预算、模型及 Python 依赖版本。仅在计算工具被选中时启动该运行的 R 进程。RDS 支持一行一细胞的 data.frame；H5AD 从 obs 的指定列读取数据，经本地 CSV 交给 R。样本身份和原始表达值均不进入模型上下文。设计额外字段保留在本地，并在观察中标出未评估信息。用户填写的研究方向和本地 Skill 正文须适合发往其所选模型。

R 会话使用独立临时 HOME、环境变量白名单和 Linux prlimit。当前限额为每个 R 进程 2 GiB 虚拟内存、90 秒 CPU、单文件 64 MiB，每个 cell 超时 30 秒。测试在 R 进程内核对实际地址空间上限及测试秘密缺席。模型仅能选择静态可信脚本；本阶段面向用户信任的本地输入及 kernelspec。文件系统、联网和整进程树的容器级隔离仍待实现。H5AD 转换在控制进程内执行，大型数据的内存峰值待验证。

每次执行保存 R 脚本，Notebook 记录 sessionInfo、随机种子和实际输出。SQLite 保存计算意图、证据、研究问题及其版本。结构化证据引用绑定产物、执行脚本、初始化脚本和运行配置的哈希，H5AD 还绑定本地元数据副本。最终报告复核引用，区分程序读回的事实与模型解释。程序尚不能核实解释文字中的任意自然语言主张。

## 阶段 3 · 规划、计算、评审和停止

StateGraph 单独调度每次模型决定、工具执行及评审。可创建和修订问题、变更问题状态、加载零个或多个 Skill、选择计算、提议停止。缺失设计信息按未知处理。Critic 可要求继续分析，最后两个模型调用优先留给结束提案和评审。评审退回且预算耗尽时保存部分事实，报告标记 BUDGET_EXHAUSTED。模型请求失败、执行失败或数据完整性异常会留下失败状态；超时或死亡的进程不会自动重跑其代码。

图检查点和科研记忆分库存储。测试验证检查点重新打开、证据文件被修改后不能进入结论、Critic 要求返工后同一问题产生新版本并引用第二个真实 R 结果。运行器拒绝复用任何已有输出目录。中途进程退出后从确定边界续跑、更细粒度的暂停/审批、R 对象恢复，以及不确定外部请求的用量对账仍待实现。

## 阶段 4 · 结果与复现

首次工程运行在 outputs/v2-metadata-benchmark-01 中通过初始四例。复核时发现初版将批次混杂和缺少重复也当成禁止计算样本内差值的理由，因此丢失了有效描述信息。补充评估规则后，先保留可识别的观察值，再评审组别归因是否有足够证据。第二次运行使用全新目录。下表数值均从最终报告引用的 R 产物读回。

| 用例 | 每组实验单位数 | 参照均值 | 目标均值 | 差值（细胞/单位） | 结束状态及范围 |
| --- | ---: | ---: | ---: | ---: | --- |
| 采集量偏移 | 4 | 9 | 13 | +4 | COMPLETED，描述观察样本 |
| 无偏移 | 4 | 9 | 9 | 0 | COMPLETED，NO_OBSERVED_DIFFERENCE |
| 批次混杂 | 4 | 9 | 13 | +4 | INSUFFICIENT_DATA，组别与批次完全重合 |
| 无重复 | 1 | 8 | 12 | +4 | INSUFFICIENT_DATA，缺少生物学重复 |

每例 4 次离线模型驱动调用，独立检查结束状态、结果类别、引用数值及限制，四例均通过。额外 H5AD 集成测试使用两个 R 工具验证评审返工。预算、任意 R 工具拒绝、跨运行证据拒绝、按需 Skill、历史目录保护、错误及超时进程回收均有回归测试。最终 V2 套件 10 项通过；在 V2 venv 中重跑 V1 套件 16 项通过。四本基准 Notebook 均通过 nbformat.validate。[逐例评分](../../outputs/v2-metadata-benchmark-02/scores.json)

在仓库根目录运行下列命令。最后一条需要提供一个尚不存在的新目录。真实内核集成测试需要本地套接字权限；省略 BDA_TEST_R_KERNEL 时跳过 3 项。

```bash
/tmp/bda-v2-dev-env/bin/python -m unittest discover -s v1_tests -v
BDA_TEST_R_KERNEL=aidd_r /tmp/bda-v2-dev-env/bin/python -m unittest discover -s v2_tests -v
/tmp/bda-v2-dev-env/bin/python -m biodiscovery.agent --help
/tmp/bda-v2-dev-env/bin/python -m benchmarks.v2.run outputs/v2-metadata-benchmark-repeat \
    --rscript /home/giselle/miniconda3/envs/AIDD/bin/Rscript --kernel aidd_r
```

评估入口 evaluate 接受 runner、model_factory 和预算，供后续对照使用。当前结果验证了工程链路和四项预定义描述性检查。真实模型发现能力、与通用 ReAct 基线的差异、真实单细胞科学结论均待独立评估。后续优先验证真实 Seurat 对象的元数据读取和可恢复的执行边界，然后再扩大计算能力。线上 CLI 须显式指定 --use-configured-model；本轮所有研究运行均离线。
