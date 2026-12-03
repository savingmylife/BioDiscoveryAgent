# 分细胞类型的 Hallmark GSEA Skill

检查了 outputs/v1-first 和 outputs/v1_1-deg 的完整 DE 表头，两份均有有向效应量、P 值与 FDR，均缺 Welch t。differential_expression.py 现在输出同一次 Welch 检验的统计量，并提升 DE Skill 版本。历史文件保留原样。

biodiscovery/gsea.py 复用原 DE 计算和现有 Skill 调用接口，另提供从完整 DE 表离线计算的 run_prerank。按细胞类型使用 GSEApy 1.1.8 和人类 Hallmark 2024.1.Hs 全集，1000 次排列，种子 42。结果对象支持全局覆盖摘要、分细胞类型及通路分页查询、逐行 Evidence 核实。与 DE 共用 research_tools.py 的分页方法。当前 Conda 环境已安装固定依赖，并在 environment.yml 登记。固定 GMT、方法和数据来源见 [Skill 说明](../../skills/gsea/SKILL.md)。

本地命令 `python -m unittest -v v1_tests.test_gsea v1_tests.test_de v1_tests.test_v11.GlobalResultsTest.test_queries_and_row_verification` 通过 5 项测试。集成夹具有 2 个细胞类型、每型 72 个基因。实际调用 prerank，检验相反方向的 NES、相同排序的重复结果、历史表回退以及从查询、SQLite Evidence 到猜想输入和报告的传递。另覆盖无可检验集合、缺失或校验失败的 GMT 和重复基因。使用模型替身，未调用外部模型 API 或运行完整 COVID-19 流程。
