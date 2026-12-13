# Deep Agents 原型

`--harness deepagents` 通过 `create_deep_agent` 创建独立模型循环。它使用原生
TodoList、SkillsMiddleware、StateBackend 及历史压缩中间件。文件工具只访问
虚拟状态。Skill 指南来自运行快照，禁止改写。模型只能通过共享的科研工具端口
执行计算。Controller 和 Deep Agents 使用同一个隔离 R Kernel 实现、对象引用、
证据和 Notebook 写入路径。

原型需要独立的 Python 3.12 环境。用 `requirements-deepagents.txt` 安装可选依赖。
显式指定原 Conda R 前缀及 kernelspec 目录。V5 默认入口仍使用原环境。

```bash
export BDA_R_CONDA_PREFIX="$CONDA_PREFIX"
export JUPYTER_PATH="$CONDA_PREFIX/share/jupyter"
python -m biodiscovery.agent DATASET NEW_RUN --research RESEARCH.json \
  --harness deepagents --use-configured-model
```

模型请求和总结继续使用已有 Anthropic 兼容传输。试验中由 LangChain ChatAnthropic
转换 Deep Agents 消息，固定该适配器版本。所有实时调用，包括经同一模型实例
产生的框架压缩调用，均计入同一科研请求预算。报告阶段仍沿用共享总结逻辑。

本轮对照用相同的模拟 Seurat 数据、研究目标、设计、模型与九次请求预算。
两边都从同一 Python 3.12 环境进入同一个 Conda R 安装。Deep Agents 可能为
提示增加供应商缓存字段，应同时比较新输入 Token 和缓存读取量。

`scripts/make_harness_fixture.R` 可生成相同统计设计的模拟数据。设计 JSON 使用
`{"unit_field":"unit","group_field":"condition","reference":"control","target":"treated"}`。
Alpha 的供者平均比例预设为 20.5% 与 50.5%。指标用
`python scripts/evaluate_run.py V5_RUN DEEP_RUN` 重算。

离线接口验收使用隔离 R 与模拟 provider，验证了原生任务工具、原生 Skill
读取、共享 R 工具执行和证据引用的完成调用。真实对照中未观察到需要触发框架
历史压缩的独立调用，长程压缩收益尚待验证。

## 实际对照结果

| 运行 | 请求 | 新输入 Token | 缓存读取 Token | 结构化执行成功 | 证据 | 交付 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| harness-ab-v5-03 | 7 | 121550 | 0 | 10 | 11 | 完成，包含图与效应量 |
| harness-ab-deepagents-03 | 9 | 16842 | 100032 | 0 | 0 | 耗尽预算，只有阶段总结 |
| harness-ab-deepagents-04 | 9 | 108211 | 9920 | 2 | 2 | 耗尽预算，保留描述性计算结果 |

第三号 Deep Agents 运行暴露了虚拟文件系统与已加载 R 对象之间的说明缺口。
第四号运行加入显式数据绑定、剩余预算及对象引用，减少了目录查询，仍主要停留在
元数据探索。原生任务工具被调用一次，阶段总结也在输出上限处截断。每轮注入
近期笔记与证据摘要是在第四号运行后补充的处理，已通过离线接口验收。

同一试验的 V5 得出 30 个百分点的正确差异并交付图表，报告把共享同一数据的两种
检验表述为独立实现，并有把不同检验校正 P 值合并描述的问题。结论仍需要按
各自方法逐项核对。当前实验支持保留 V5 为默认入口，Deep Agents 作为可运行的
实验入口。单一模拟目标不能衡量真实队列的长程科研产出。

## 科研适配与接口验收

默认只给框架的虚拟文件层配置 `read_file`。原生 Skill 索引仍启用，入口页只列
注册操作与参数，深入方法说明在同目录的 `guide.md` 和 `references/`。科研工具
仍通过共享执行器验证，传输层省去重复的脚本枚举。待办提示只用于记录待回答的
科学问题及所需证据，短任务无需逐步维护清单。当前状态会提供剩余预算、对象引用、
近期证据和科研笔记。

- `BDA_DEEP_COMPACT_TOKENS` 为空或 0 时采用 Deep Agents 原生默认阈值。可在
  接口验收时指定较低阈值强制触发原生压缩。真实请求日志用 `source=compaction`
  标识这类调用。压缩调用计入科研请求预算。
- `BDA_DEEP_TOKEN_BUDGET` 是科研调用的保守预估闸门。它会在发出下个请求前核对
  已报告 Token、预计请求大小及输出余量。阶段总结使用独立的预留请求，服务端实际
  计费仍以网关记录为准。

九次请求的 Qwen 短验收中，新原型在第 4 轮开始组成计算，归档六条证据，阶段总结
复现 Alpha 的 +30 个百分点。模型仍用了六次指南读取，并在预算内未主动结束。
同一短任务的旧原型停留在数据画像。该结果仅作为接口与早期推进检查。

强制压缩试跑先暴露了一个日志问题：Prompt 快照只接受 JSON 用户消息。修复后，
真实模型日志记录了第 3 次请求的成功原生压缩，随后恢复科研工具执行。其余
长程试跑已中断，日志与已经归档的证据保留，完整科研结论由独立的全程实验验收。
