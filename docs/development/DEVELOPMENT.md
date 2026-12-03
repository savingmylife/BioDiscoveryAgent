# CellVoyager 开发记录

## 当前 Agent 工作流程

原版 Baseline 从 `run_biodiscovery.py` 进入，由 `AnalysisAgentV2.run` 调用 `HypothesisGenerator.generate_idea` 生成方案，再由执行器运行、解释分析并记录历史。原版的代码审查、反馈整合和 Notebook 执行逻辑继续由这条路径使用。

V1.1 的独立入口是 `python -m biodiscovery.discovery_v1 DATASET OUTPUT`。已有 DE 设计文件和 CLI 用法继续适用；当前版本首次运行使用新输出目录。

Hallmark GSEA 可通过 `python -m biodiscovery.gsea DATASET NEW_OUTPUT` 使用同一流程。从现有完整 DE 表离线计算的入口见 [GSEA Skill](../../skills/gsea/SKILL.md)。

1. 入口读取 H5AD 的客观摘要，将设计与数据适用性检查交给当前 Skill。工作流版本、数据指纹、设计、Skill 标识及版本共同限定检查点的复用范围。
2. Controller 调用固定计算，保存方法、参数和产物记录，再让 Skill 从记录打开结果对象。默认 DE 使用原有供者级 pseudobulk、Welch 检验及 BH 校正。
3. 在 Evidence Discovery 阶段首次调用模型。结果对象提供全局摘要、引用格式和查询工具，并从产物核实模型选择的引用。SQLite 分别保存客观事实和可修订的解释。
4. 模型按事实声明的指标、单位及范围形成至多三个实质不同的猜想。逐个检索文献，按文献、统计学及生物学意义批判，按反馈修订，最多两轮评审。报告展示实际指标和已核实的记录。

## 2026-12-03 · V1 首次真实运行与文档建档

| 改动 | 实现位置与职责 |
|---|---|
| 独立入口与调度 | [discovery_v1.py](../../biodiscovery/discovery_v1.py) 负责数据识别和运行隔离；[v1_pipeline.py](../../biodiscovery/v1_pipeline.py) 负责阶段调度、证据行校验、候选评审与报告。 |
| 运行记忆 | [memory.py](../../biodiscovery/memory.py) 提供保存、搜索、列举、按 ID 和版本读取、追加修订。Controller 按记录类型、阶段标签和上游引用查找可复用记录。 |
| 固定计算 | [differential_expression.py](../../biodiscovery/differential_expression.py) 执行供者级分析；[Skill 说明](../../skills/differential_expression/SKILL.md) 记录输入、适用条件和效应量含义。 |
| 模型、文献和评审 | [v1_model.py](../../biodiscovery/v1_model.py) 从环境配置读取模型与凭据，调用 Anthropic 兼容接口并解析 JSON；[literature.py](../../biodiscovery/literature.py) 获取真实书目；[Scientific Critic 提示词](../../biodiscovery/prompts/scientific_critic.txt) 定义三维批判要求。 |
| 验证 | [固定 Skill 测试](../../v1_tests/test_de.py) 检查重复计算、效应方向和配对设计拒绝；[Memory 测试](../../v1_tests/test_memory.py) 检查重启、版本与隔离；[运行核验脚本](../../v1_tests/verify_run.py) 对照结果表核查候选引用。 |

**验证结果。** 首次真实运行使用 glm-5.3-flash，包含 44,721 个细胞、7 位病例供者和 6 位对照供者。8 个细胞类型进入检验，123,493 行中有 96 行全局 FDR ≤ 0.05。三个候选分别取得 4、3、1 条文献，最终均为 INSUFFICIENT_EVIDENCE。此前恢复回放新增模型调用 0 次。本次文档建档时复核既有产物，两项单元测试通过，三个候选的证据行与评审引用均通过核验。复核命令如下。[运行报告](../../outputs/v1-first/report.md) · [验证记录](../../outputs/v1-first/verification.txt)

```bash
python -m unittest discover -s v1_tests -v
python v1_tests/verify_run.py outputs/v1-first
```

**当前边界。** Memory 由 Controller 调用，尚缺模型主动读写工具和强制恢复反证的机制。阶段复用依据标签与上游 ID，变更算法或提示词后应使用新输出目录。当前字段、比较方向和三组标记针对示例数据预设；模型看到的前十行不能代表整个转录组。统计模型未调整协变量，独立验证仍待执行。
