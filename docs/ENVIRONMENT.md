# BioDiscoveryAgent V0 运行环境

在带有 systemd 用户会话、cgroup v2 及 Bubblewrap 的 Linux 主机上，从已激活的 Conda 环境运行。Python 和 `$CONDA_PREFIX/bin/R` 使用同一个 Conda 前缀。该前缀需包含项目 Python 依赖以及 R 包 `Seurat`、`SeuratObject`、`IRkernel` 和 `jsonlite`。现有版本记录为 [Python](../requirements-python-linux-64.txt) 和 [R](../requirements-r-linux-64.txt)。已有仓库本地环境可用 `source scripts/activate.sh` 激活。

默认 `ir` kernelspec 可用 `Rscript --vanilla -e 'IRkernel::installspec(sys_prefix=TRUE)'` 注册到当前环境。CLI 使用它的名称记录 Notebook 重放设置，实际计算使用当前 Conda 前缀下的固定 IRkernel 启动命令。Bubblewrap 从 PATH 查找，也可通过 `BDA_BWRAP` 指定；本机已有的 `.runtime/bin/bwrap` 可作为后备。数据应在 Conda 前缀之外。

## 自主运行

从仓库根目录执行。模型服务读取进程环境或本地 `.env` 中的 `ANTHROPIC_MODEL`、`ANTHROPIC_BASE_URL` 和 `ANTHROPIC_API_KEY`（或 `ANTHROPIC_AUTH_TOKEN`）。`--use-configured-model` 显式授权向已配置的服务发送研究数据及结果。调用者负责在启动前确认所选数据可以发送给该服务。

```bash
python -m biodiscovery.agent example/covid19.rds "outputs/covid19-auto-$(date +%Y%m%d-%H%M%S)" \
  --research example/covid19.research.json --use-configured-model
```

RDS 默认采用 `isolated`。启动时校验 Conda、R 包、用户 scope 和生效的资源限制。隔离失败时终端显示启动原因。R 内核使用只读输入、独立网络命名空间、受限目录和清理后的环境。`--mode reviewed` 对本地 R 执行逐 cell 审批。H5AD 入口保留 `trusted` 元数据操作。

首轮能力索引提供当前 R 会话已安装的包名与版本。后续可按需查询包清单、文档和对象结构。

普通 R 错误的实际信息和执行状态进入运行记录和模型反馈。模型可在同一 R 会话中继续，错误前的部分赋值可能仍在。查询错误和可恢复输出限制也进入运行记录。超时、内核退出和安全违规停止运行。

模型用 `write_research_notes` 保存自然语言科研笔记，可附计算证据引用。笔记标记为模型记录。修订使用原笔记 ID 并提供原因，`read_memory` 可查询和分页读取旧版本。执行 R 无须先建问题笔记。

模型用 `finish` 提交结论、证据、局限和未解决问题。研究请求预算耗尽后，预留请求可根据已保存的科研记录生成阶段性总结。

## 模型资源配置

| 配置 | 默认值 | 用途 |
| --- | ---: | --- |
| `--budget` | 24 | 实际请求数，含失败和重试 |
| `--finalization-budget` | 1（预算允许时） | 从总预算预留的总结请求数 |
| `BDA_MODEL_OUTPUT_TOKENS` | 8192 | 研究请求的常规输出预算 |
| `BDA_MODEL_SUMMARY_OUTPUT_TOKENS` | 同研究额度 | 预算耗尽后总结的常规输出上限 |
| `BDA_MODEL_MAX_OUTPUT_TOKENS` | 16384 | 截断重试时的输出预算上限 |
| `BDA_MODEL_CONTEXT_TOKENS` | 65536 | 模型服务的上下文容量，用于本地保守估算 |
| `BDA_MODEL_RETRIES` | 2 | 连续可恢复模型请求的额外尝试次数 |
| `BDA_CONTEXT_CHARS` | 196608 | 请求文本的本地字符限制 |
| `BDA_OUTPUT_CHARS` / `BDA_SKILL_CHARS` | 24000 / 16000 | 输出分页和 Skill 资源页的字符限制 |
| `BDA_PAGE_ROWS` / `BDA_MEMORY_PAGE_RECORDS` | 250 / 25 | 表格页和科研记录页的条数限制 |
| `BDA_CONTEXT_NOTES` / `BDA_HISTORY_ITEMS` | 24 / 32 | 进入近期上下文的笔记和行动条数 |

配置输出与上下文预算时使用服务支持的容量。上下文 token 为本地估算，实际使用量以服务响应为准。R 资源使用 `--timeout`（默认 180 秒每 cell）、`--cpu-seconds`（900 秒）、`--memory-mb`（4096）、`--threads`（1）、`--file-mb`（128）、`--capture-mb`（8）及 `--image-mb`（4）配置。示例研究配置保留其自身的组级输出约束。
