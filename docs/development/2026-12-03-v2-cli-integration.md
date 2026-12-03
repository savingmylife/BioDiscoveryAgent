# V2 通用 R 执行接入正常 CLI

起点为 dev 分支 e47101c。本次保留 LangGraph 的 decide/apply、IRkernel、Notebook、SQLite 和 Scientific Critic。研究目标只来自命令行或研究 JSON。调用示例使用项目根目录作为当前目录。

## 运行接口

`python -m biodiscovery.agent DATASET NEW_RUN --research RESEARCH.json --kernel KERNEL --use-configured-model`。JSON 支持 goal、background、constraints 和 design。显式的 --research-goal 与 --design 分别覆盖同名含义的 JSON 字段。Seurat RDS 的 CLI 默认进入 isolated；H5AD 继续走 trusted 元数据入口。保留 run_study 的原 Python 调用约定，程序化使用通用 R 时传入 mode="isolated"。模型服务使用现有环境配置。发送前应确认输入、目标及可返回的局部产物适合交给已配置的服务。

--memory-mb、--cpu-seconds、--threads、--timeout、--file-mb 直接构造 RRuntime 的 Limits，随运行清单持久化。--budget 控制模型调用次数，--literature 单独开启控制器的 Europe PMC 请求。--mode reviewed 在交互终端展示每一个 R cell 的完整转义文本、目的与声明文件；只有操作员输入 APPROVE 才继续。无终端、未批准或无法建立隔离时停止并保留记录。隔离启动失败后须显式选择 reviewed 才能走人工审核路径。

当前服务端验证配置为 Linux 用户级 systemd、cgroup v2、Bubblewrap、一个有绝对 R 路径的专用 Conda kernelspec。服务器重启后原 /tmp 环境已消失，本次使用已有 Conda 缓存和项目 requirements-v2.txt 重建临时 R、Python 环境。实际检索到的原始 RDS 位于 example/covid19.rds，其 SHA-256 与上次核验值 1a7d2501e70506b66768b77c3fb9b8452b277d561114431bf4b76a60738afcfe 一致。验证使用本地派生的去标识化视图，保留表达矩阵和细胞类型，替换供者与细胞标签，只保留研究所需的七列元数据。视图共 24,505 个基因、44,721 个细胞、13 位供者。[准备代码](../../outputs/v2-cli-validation/prepare_input.R)

## 实际调用链与核验

- 正常 CLI 将运行参数和研究正文送入图与内核。每次 model turn 能看到持久化对象 obj 和设计列表 design 的使用说明。模型仍然自行决定分析内容。原生响应如含多个调用，调度器只执行一个，在用量记录中标明其他请求。对无可执行调用的响应，记录停止原因、内容块类型和实际 SDK 用量。
- 将 dataset-profiling 的正文、参考和脚本上移一级；与 e47101c 中三份原件逐字节相同。加载后保留小型 Skill 正文；长文保留首尾，支持按字符偏移继续读。资源名称跟随加载结果返回。读取使用已加载 Skill 的目录文件描述符，逐层拒绝符号链接，只读取有界的普通文本文件。
- R 文本输出保存为带哈希的完整本地副本。模型通过 execution_id 和字符偏移分页读取，包括普通 R 错误的输出。另可选择 notebook_json 格式读取原始输出块和 MIME 数据。PNG 字节经验证后作为图像块传递，修复了 IRkernel 换行编码导致的解码异常。支持按 ID 查找已归档文件。代码错误保留 Notebook 并允许修复；超时停止，独立目录保护历史执行。
- 结束提案检查引用及产物完整性，将统计判断留给科研评审。移除了依赖特定差值列的结束条件。错误、超时及待审批工具请求也写入工具日志。
- 在真实 Seurat 内核中检查了输入只读、项目 .env 不可见、内核环境没有控制器哨兵变量、网络命名空间不同。故意触发普通错误后修复代码，跨调用变量仍可用，返回数值 42、可解码 PNG 和 CSV。检查了框架退出后无剩余 bda scope。[真实内核 Notebook](../../outputs/v2-cli-validation/isolation/research.ipynb)
- 独立的检索连通性检查经 V2 的 search_literature 分支向 Europe PMC 发出公开方法学查询，返回两条书目和检索元数据。此检查使用确定性工具请求，不属于下文模型自主作出的文献选择。[检索记录](../../outputs/v2-cli-validation/literature-check/report.json)

## 真实模型观察

同一份 example/covid19.research.json，模型 glm-5.3-flash，1 线程、4 GiB、120 CPU 秒、每个 cell 45 秒、每个文件 32 MiB。两次运行累计发出 7 次模型请求。

| 运行 | 调用数 | 观察 |
| --- | ---: | --- |
| live | 1 | 原有单调用网关拒绝回复，抛出 ValueError；这次未保存具体块类型和 token，费用未知。 |
| live-02 | 6 | 加载 dataset-profiling，自主提出设计核查问题，修复未知问题 ID 后进入隔离内核。两次文件搜索返回真实观察，第三次搜索超时，图停止。SDK 记录输入 14,227、输出 1,038 tokens。 |

第二次运行说明模型能根据工具错误修改请求，但它将 Skill 中的独立脚本使用示例误用于已经加载对象的持久化会话。结果只涉及文件查找，无法支持免疫细胞状态或机制判断。随后在每轮上下文明确了已加载对象、运行时设计和 Skill 资源所在位置；保留 Skill 原文。未将工程验证或目录搜索计为多轮生信分析成功。nbclient 在超时退出时曾报告待清理的异步输出轮询任务，隔离 scope 已回收。[首次报告](../../outputs/v2-cli-validation/live/report.md) · [第二次报告](../../outputs/v2-cli-validation/live-02/report.md) · [用量](../../outputs/v2-cli-validation/live-02/usage.json)

## 测试

```bash
source outputs/v2-cli-validation/env.sh
BDA_TEST_SEURAT_RDS="$PWD/outputs/v2-cli-validation/study.rds" BDA_TEST_R_KERNEL=seurat-r \
  /tmp/bda-v2-dev-env/bin/python -m unittest discover -s v2_tests -v
/tmp/bda-v2-dev-env/bin/python -m unittest discover -s v1_tests -v
```

V2 14 项通过，包含正常 CLI、更换研究目标、隔离 Seurat 实算、长输出分页、实际 PNG 工具消息、普通代码错误修复、待审批停止、Skill 资源及非特定 schema 的评审。V1 首次运行有两项因本地 GMT 缺失而出错，随后从已有本地副本恢复了与 V1 预设 SHA-256 相符的忽略文件，复跑 16 项通过。工程测试中的确定性驱动单独计数。
