# BioDiscoveryAgent V2 运行环境

在带有 systemd 用户会话、cgroup v2 及 Bubblewrap 的 Linux 主机上，从已激活的 Conda 环境运行。Python 和 `$CONDA_PREFIX/bin/R` 使用同一个 Conda 前缀。该前缀需包含项目 Python 依赖（[V2 依赖](../requirements-v2.txt)）以及 R 包 `Seurat`、`SeuratObject`、`IRkernel` 和 `jsonlite`。

默认 `ir` kernelspec 可用 `Rscript --vanilla -e 'IRkernel::installspec(sys_prefix=TRUE)'` 注册到当前环境。CLI 使用它的名称记录 Notebook 重放设置，实际计算使用当前 Conda 前缀下的固定 IRkernel 启动命令。Bubblewrap 从 PATH 查找，也可通过 `BDA_BWRAP` 指定；本机已有的 `.runtime/bin/bwrap` 可作为后备。数据应在 Conda 前缀之外。

## 自主运行

从仓库根目录执行。模型服务读取进程环境或本地 `.env` 中的 `ANTHROPIC_MODEL`、`ANTHROPIC_BASE_URL` 和 `ANTHROPIC_API_KEY`（或 `ANTHROPIC_AUTH_TOKEN`）。`--use-configured-model` 启用 SDK；缺省 `restricted` 还要求审批将发送给该服务的完整请求。使用 `--approve-disclosure` 在本地审阅请求和图像，再用审批 ID 批准。仅在已明确授权全部选定运行数据外发时使用 `--disclosure authorized`。

```bash
python -m biodiscovery.agent example/covid19.rds "outputs/covid19-auto-$(date +%Y%m%d-%H%M%S)" \
  --research example/covid19.research.json --use-configured-model --approve-disclosure
```

RDS 默认采用 `isolated`。启动时校验 Conda、R 包、用户 scope 和生效的资源限制。隔离失败时终端显示启动原因。R 内核使用只读输入、独立网络命名空间、受限目录和清理后的环境。已授权全部所选运行数据外发时，可显式选择逐 cell 审批的 `--mode reviewed`。H5AD 入口保留 `trusted` 元数据操作。

V2.3 无需打开新的发现开关。模型从本轮能力索引和同一 R 会话的简要运行信息选择工具。包清单、文档和对象结构由模型按需读取。[能力发现和长程 CLI 示例](development/2026-12-06-v2.3-capability-discovery.md)

普通 R 错误、查询错误和可恢复输出限制留在运行记录中，R 会话保留。经外发策略批准后才向模型返回。超时、内核退出和安全违规停止运行。授权模式中的文献检索需要通过 `--literature` 单独启用。

## 模型资源配置

| 配置 | 默认值 | 用途 |
| --- | ---: | --- |
| `--budget` | 24 | 实际请求数，含失败和重试 |
| `--finalization-budget` | 1 | 从总预算预留的评审或收敛请求数 |
| `BDA_MODEL_OUTPUT_TOKENS` | 8192 | 研究请求的常规输出预算 |
| `BDA_MODEL_CRITIC_OUTPUT_TOKENS` / `BDA_MODEL_SUMMARY_OUTPUT_TOKENS` | 同研究额度 | 独立配置评审和总结的常规输出上限 |
| `BDA_MODEL_MAX_OUTPUT_TOKENS` | 16384 | 截断重试时的输出预算上限 |
| `BDA_MODEL_CONTEXT_TOKENS` | 65536 | 模型服务的上下文容量，用于本地保守估算 |
| `BDA_MODEL_RETRIES` | 2 | 连续可恢复模型请求的额外尝试次数 |
| `BDA_CONTEXT_CHARS` | 196608 | 请求文本的本地字符限制 |
| `BDA_OUTPUT_CHARS` / `BDA_SKILL_CHARS` | 24000 / 16000 | 输出分页和 Skill 资源页的字符限制 |
| `BDA_PAGE_ROWS` / `BDA_MEMORY_PAGE_RECORDS` | 250 / 25 | 表格页和科研记录页的条数限制 |
| `BDA_CONTEXT_NOTES` / `BDA_HISTORY_ITEMS` | 24 / 32 | 进入近期上下文的笔记和行动条数 |

配置输出与上下文预算时使用服务支持的容量。上下文 token 为本地估算，实际使用量以服务响应为准。R 资源使用 `--timeout`（默认 180 秒每 cell）、`--cpu-seconds`（900 秒）、`--memory-mb`（4096）、`--threads`（1）、`--file-mb`（128）、`--capture-mb`（8）及 `--image-mb`（4）配置。示例研究配置保留其自身的组级输出约束。

## 离线验收

```bash
BDA_TEST_R_KERNEL=ir BDA_TEST_ISOLATED=1 \
  python -m unittest v2_tests.test_cli_integration.IsolatedCliTest -v
```

本机用 CellVoyager 环境验证。Python 与 R 复用同一前缀。测试用仓库的 COVID-19 RDS 和离线模型驱动，覆盖隔离启动、输入只读、凭据隔离，以及 R 计算错误、查询错误和 2 MiB 输出捕获上限后的同会话继续执行。
