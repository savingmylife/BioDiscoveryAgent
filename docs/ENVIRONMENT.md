# BioDiscoveryAgent 运行环境

在带有 systemd 用户会话、cgroup v2 及 Bubblewrap 的 Linux 主机上，从已激活的 Conda 环境运行。Python 和 `$CONDA_PREFIX/bin/R` 使用同一个 Conda 前缀。该前缀需包含项目 Python 依赖以及 R 包 `Seurat`、`SeuratObject`、`IRkernel` 和 `jsonlite`。现有版本记录为 [Python](../requirements-python-linux-64.txt) 和 [R](../requirements-r-linux-64.txt)。使用 `conda activate` 激活已安装的环境。

默认 `ir` kernelspec 可用 `Rscript --vanilla -e 'IRkernel::installspec(sys_prefix=TRUE)'` 注册到当前环境。CLI 使用它的名称记录 Notebook 重放设置，实际计算使用当前 Conda 前缀下的固定 IRkernel 启动命令。Bubblewrap 从 PATH 查找，也可通过 `BDA_BWRAP` 指定；本机已有的 `.runtime/bin/bwrap` 可作为后备。数据应在 Conda 前缀之外。

## 离线基因注释

R 4.5.3、Bioconductor 3.22 和 AnnotationDbi 1.72.0 已验证可加载人和小鼠 OrgDb 3.22.0。使用对应 Bioconductor 版本的源码包，将这两个注释包单独安装到 Conda 前缀的 `lib/R/site-library`。它在现有 `lib/R/library` 之前搜索，旧注释包可保留在原位置。离线内核从只读 Conda 前缀读取 SQLite 和其他知识资源。 [人类 OrgDb](https://bioconductor.posit.co/packages/3.22/data/annotation/html/org.Hs.eg.db.html) · [小鼠 OrgDb](https://bioconductor.posit.co/packages/3.22/data/annotation/html/org.Mm.eg.db.html)

```bash
R CMD INSTALL --library="$CONDA_PREFIX/lib/R/site-library" \
  org.Hs.eg.db_3.22.0.tar.gz org.Mm.eg.db_3.22.0.tar.gz
Rscript --vanilla -e 'for (p in c("org.Hs.eg.db", "org.Mm.eg.db")) { loadNamespace(p); print(packageVersion(p)) }'
```

本次使用的人和小鼠源码包 SHA-256 分别为 `d1bddc418d000325874b86937f195399e58c68c029cc3c2ee1577adbef0d2a2e` 和 `63eb3ea5b0da0a1650007eaf6c27aa7de4738e7b3ff03c94851fbbb9da52919a`。重放分析时可将 `map_gene_ids()` 返回的映射对象随结果归档，供后续分析沿用同一版本和对应关系。 [资源与映射接口](../skills/transcriptional-function/functional-enrichment/references/interfaces.md)

## 自主运行

从仓库根目录执行。模型服务读取进程环境或本地 `.env` 中的 `ANTHROPIC_MODEL`、`ANTHROPIC_BASE_URL` 和 `ANTHROPIC_API_KEY`（或 `ANTHROPIC_AUTH_TOKEN`）。`--use-configured-model` 显式授权向已配置的服务发送研究数据及结果。授权后，模型可读取研究设计，并通过工具按需访问科研数据、执行输出及归档结果。调用者负责确认所用数据可以发送给已配置的服务。

```bash
python -m biodiscovery.agent AUTHORIZED_DATA.rds NEW_RUN \
  --research AUTHORIZED_RESEARCH.json --use-configured-model
```

CLI 和 Python API 的 RDS 默认采用 `isolated`，H5AD 默认采用 `trusted`。启动时校验 Conda、R 包、用户 scope 和生效的资源限制。隔离失败时终端显示启动原因。R 内核使用只读输入、独立网络命名空间、受限目录和清理后的环境。`--mode reviewed` 对本地 R 执行逐 cell 审批。H5AD 入口保留 `trusted` 元数据操作。

首轮能力索引提供当前 R 会话已安装的包名与版本。后续可按需查询包清单、文档和对象结构。

启用 Skill 的运行会把已索引的 Skill 指南、脚本和资源归档到运行目录的 `skills/`，模型从同一份归档读取说明。隔离运行把归档只读挂载到内核的 `/skills`，经逐 cell 审批的运行使用归档目录的绝对路径。`BDA_SKILL_ROOT` 指向对应目录，通过 `execute_r` 在持久会话中调用 `source()` 即可加载脚本及共享依赖。

重放 Notebook 时保留运行目录中的 `skills/`、`workflow.json` 和其他运行文件，从该目录启动 R Kernel，并按 Notebook 的 `metadata.replay.bindings` 设置输入路径。Skill 示例默认从相对路径 `skills/` 读取。`workflow.json` 中的 `skill_resources_sha256` 记录归档校验值，`skill_scripts_sha256` 单列 R 脚本。

普通 R 错误的实际信息和执行状态进入运行记录和模型反馈。模型可在同一 R 会话中继续，错误前的部分赋值可能仍在。查询错误和可恢复输出限制也进入运行记录。超时、内核退出和安全违规停止运行。

模型用 `write_research_notes` 保存自然语言科研笔记，可附计算证据引用。笔记标记为模型记录。修订使用原笔记 ID 并提供原因，`read_memory` 可查询和分页读取旧版本。执行 R 无须先建问题笔记。

模型用 `finish` 提交结论、证据、局限和未解决问题。研究请求预算耗尽后，程序先保存 `report.json`、`usage.json` 和 Notebook，再发出预留的总结请求。总结尚未返回时，报告用 `summary.status: pending` 标记阶段状态。

## 模型资源配置

| 配置 | 默认值 | 用途 |
| --- | ---: | --- |
| `--budget` | 24 | 实际请求数，含失败和重试 |
| `--finalization-budget` | 1（预算允许时） | 从总预算预留的总结请求数 |
| `BDA_MODEL_OUTPUT_TOKENS` | 8192 | 研究请求的常规输出预算 |
| `BDA_MODEL_SUMMARY_OUTPUT_TOKENS` | 同研究额度 | 预算耗尽后总结的常规输出上限 |
| `BDA_MODEL_MAX_OUTPUT_TOKENS` | 16384 | 截断重试时的输出预算上限 |
| `BDA_MODEL_CONTEXT_TOKENS` | 256000 | 本地 Token 容量上限，按实际模型窗口覆盖 |
| `BDA_MODEL_RETRIES` | 2 | 连续可恢复模型请求的额外尝试次数 |
| `BDA_CONTEXT_CHARS` | 1048576 | 请求文本的本地字符限制 |
| `BDA_RESEARCH_CONTEXT_SOFT_TOKENS` | 模型硬上限的 40%，最多 48000 | 设为 0 使用默认值。正整数覆盖值须低于模型硬上限 |
| `BDA_CONSOLE_PROGRESS` | 1 | 向 stderr 输出逐轮与工具进度。设为 0 关闭。pytest 下仅显式设为 1 时输出 |
| `BDA_OUTPUT_CHARS` / `BDA_SKILL_CHARS` | 24000 / 16000 | 输出分页和 Skill 资源页的字符限制 |
| `BDA_PAGE_ROWS` / `BDA_MEMORY_PAGE_RECORDS` | 250 / 25 | 表格页和科研记录页的条数限制 |
| `BDA_MODEL_TIMEOUT_SECONDS` | 300 | 每次 API 调用的 SDK 超时配置 |

可在启动命令前设置 `BDA_MODEL_CONTEXT_TOKENS=256000 BDA_CONTEXT_CHARS=1048576`，覆盖已有的 `.env` 值。

配置输出与上下文预算时使用服务支持的容量。上下文 token 为本地估算，实际使用量以服务响应为准。R 资源使用 `--timeout`（默认 180 秒每 cell）、`--cpu-seconds`（900 秒）、`--memory-mb`（4096）、`--threads`（1）、`--file-mb`（128）、`--capture-mb`（8）及 `--image-mb`（4）配置。

研究和总结输出预算作为 `max_tokens` 发送。模型 ID 由 `ANTHROPIC_MODEL` 指定，Claude 客户端的 `ANTHROPIC_DEFAULT_HAIKU_MODEL`、`ANTHROPIC_DEFAULT_SONNET_MODEL` 和 `ANTHROPIC_DEFAULT_OPUS_MODEL` 不参与此项目的模型选择。字符上限、上下文 Token 估算和重试次数在本地使用。在 `model_turns.jsonl` 的 `context_budget` 中可查看实际触发的限制、请求估算和保留轮数。分析前后通过文件标识、大小及修改时间检查原始输入，运行初始值保留 SHA-256。

### 本地容量与安全边界

设置科研输入软目标后，优先保留最新完整交互、近期实际计算结果、刚回读的记录以及不可重取的信息。旧的归档批次可整体退出请求，科研笔记和最新 Notebook 解释引用的证据可以带有原始输出预览和回读入口。必要批次可以超过软目标，仍受原有字符和上下文 Token 硬上限约束。总结使用原有独立预算。

| 边界 | 处理依据 |
| --- | --- |
| 历史轮数、常驻笔记数量和笔记长度 | 没有固定轮数或笔记数量上限。完整内容按硬上限和已启用的软目标裁剪。长笔记可用 `record_id`、`version`、`text_offset` 分页。 |
| R 文档和 Skill | 文档使用普通 R 输出分页额度。Skill 单页由 `BDA_SKILL_CHARS` 限制，可指定更短的 `limit`，以 `next_offset` 继续。 |
| 搜索、列表和 Notebook 索引 | 保留有界默认页大小，防止一次查询展开全部记录。列表页按条数继续，Notebook 正文按 `cell_id` 和字符偏移继续。SQLite 的单次列表读取最多 100 条；模型端分页需要额外一条来判断下一页。 |
| 文本、表格和图像 | `BDA_OUTPUT_CHARS`、`BDA_PAGE_ROWS` 和 `--image-mb` 控制每次反馈。图像额度按该工具结果的图像总字节数计算，其余图像可通过归档引用逐张读取。超出捕获预算的输出有不完整标记，不登记为计算证据。 |
| 自动文件发现及显式路径 | 保留扫描深度与条目上限、每次最多 64 个显式路径及长度验证。它们用于限制 R 导出的目录遍历、文件描述符和快照成本；显式路径仍受目录与字节限制。 |
| 请求与运行资源 | 保留 API 重试、超时、总请求数及 R 资源限制。输出预算是项目配置，估算 Token 和按图像计费的估算值不能替代服务侧计数。 |
| 预览、折叠及短诊断 | 只在受限视图中使用。运行记录保留原始文件、Notebook 输出和页源；启动失败的终端诊断单独截取末尾。 |
| 原始输入完整性 | 校验运行开始时的 SHA-256，运行中用文件设备、inode、大小、mtime 和 ctime 检查变化。此检查依赖文件系统元数据，不能替代不可变快照或防御主动操纵文件系统。 |

## 文献服务

文献工具默认使用 NCBI PubMed 和 PMC。在主服务请求失败或无法获取所需内容时，
按需使用 Europe PMC。检索词应仅包含可公开的信息。

可通过环境变量 `NCBI_API_KEY` 提供可选的 E-utilities API Key。
`NCBI_EMAIL` 可提供请求联系邮箱。客户端在同一进程内对 NCBI 请求限速，
每次请求的服务、耗时及脱敏错误记录在 `tool_calls.jsonl` 的 `literature_http` 字段。
