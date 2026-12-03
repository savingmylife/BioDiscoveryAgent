# 通用工作流使用 Skill 的分析结果

discovery_v1.py 保留 H5AD 摘要与默认 DE 入口。所选 Skill 校验设计、检查数据适用性并执行固定计算。v1_pipeline.py 保存计算元数据，并由 Skill 按记录的产物位置打开结果。运行签名升级为 open-discovery-4，包含 Skill 标识和版本。

DE 沿用 differential_expression.run_skill。其结果对象提供 summary、query_tools、verify 三个方法，分别声明概览、指标和引用格式，开放查询，回读所引记录。DE 的完整显著结果、供者级查询、比较方向和多重校正语义都保留在这一层。

global_discovery.py 使用结果对象核实引用，分别保存事实与模型解释。猜想和 Scientific Critic 按实际指标、单位和核实范围解释记录。run_report.py 从事实的来源、范围、指标说明和记录字段生成报告。

本地执行 test_de、test_open_context 及 test_v11 中的结果查询、精度、解释修订三项测试，共八项通过。一次测试使用两个样本的模拟时长，以样本名作为引用，验证工具查询、SQLite Evidence、有效猜想及报告中的分钟单位和范围。模型与检索均使用本地替身，本轮验证范围为编排和字段传递。
