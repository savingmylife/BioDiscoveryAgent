# BioDiscoveryAgent V0

## 项目目标

BioDiscoveryAgent 是由用户研究方向引导的单 Agent 科研系统。模型自主提出问题、选择分析方法、解释结果和决定何时结束。Controller 负责权限、预算、执行、状态和记录。Python 负责工程逻辑，R 优先负责生信计算。Seurat/RDS 支持通用 R 分析，H5AD 提供 trusted 元数据操作。

## 开发约束

- 保留 LangGraph、原生工具调用、持久 R 会话、SQLite、Notebook 与执行隔离。依赖新结果或 ID 的行动等待工具反馈。科研结论以可追溯的计算和真实文献为依据。
- 保持原始数据只读，保护凭据、已有运行结果和用户工作区修改。自由 R 代码依赖隔离或逐 cell 审批。隔离失败时停止启动。
- 开始前检查 Git 状态。按任务范围检查源码并运行离线回归，区分实测、模拟与跳过。外发研究数据、真实模型实验或变更环境需要用户授权。保留用户对提交和推送的控制。

## 环境使用

使用已安装的 Conda 环境，从仓库根目录运行。Python 与 R 应使用同一前缀。已有项目本地环境可用 `source scripts/activate.sh` 激活。RDS CLI 默认使用 `isolated`，需要 Linux systemd 用户会话、cgroup v2 和 Bubblewrap。运行参数与环境变量见 [运行环境](docs/ENVIRONMENT.md)。

```bash
python -m biodiscovery.agent DATASET NEW_RUN --research RESEARCH.json --use-configured-model
```

## 源码导航

| 路径 | 职责 |
| --- | --- |
| `biodiscovery/agent.py` | CLI、运行生命周期及最终报告 |
| `biodiscovery/core/workflow.py`、`context.py` | 调度、工具注册、证据校验和有界请求视图 |
| `biodiscovery/core/model.py`、`prompts/` | 模型客户端、工具 Schema 和角色指令 |
| `biodiscovery/core/runtime.py`、`isolation.py`、同目录 R 文件 | R 初始化、工具计算和权限边界 |
| `biodiscovery/core/notebook.py`、`artifacts.py` | 执行记录、产物归档和分页读取 |
| `biodiscovery/core/skills.py`、`skills/` | Skill 索引及按需加载 |
| `biodiscovery/memory.py`、`biodiscovery/literature.py`、`biodiscovery/core/literature.py` | SQLite 记忆、文献适配器和运行内归档 |
| `scripts/literature_experiment.py` | 独立文献实验入口 |
