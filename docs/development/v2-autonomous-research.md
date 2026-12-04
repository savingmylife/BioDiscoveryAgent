# V2 自主科研离线验收

基准为 `4f93f0e`。run08 第 2 次模型请求发起 R 观察，R 执行成功，外发检查把设计中作为字段名的 `donor_id` 误判为个体标识。run09 前 4 次请求产生工具反馈，第 5 次响应以 `max_tokens` 停止，使用量为 2400 个输出 token。该响应的部分 R 工具调用没有执行，会话随后因协议错误结束。

离线回归使用当前 Conda 环境的隔离 IRkernel、`example/covid19.rds` 和 SDK 模拟响应。重放 run08 的真实 R 观察代码与 run09 的截断工具响应；随后模拟临时 503、普通 R 错误、无效参数、问题修订及 Critic 内串行计算。核对重试计账、截断调用未执行、依赖动作跳过、先前 R 赋值可用、Notebook 有效，以及预算耗尽保留证据、笔记、开放问题和待评审提案。工程验证使用已记录的形状及会话行为作为断言。

```bash
BDA_TEST_R_KERNEL=biodiscovery_r BDA_TEST_ISOLATED=1 BDA_TEST_COVID_RUN08_KERNEL=ir \
  python -m unittest discover -s v2_tests -v
```

历史重放需要本地 `outputs/covid19_run08` 和 `outputs/covid19_run09`。真实服务的上下文容量、缓存与长请求行为，以及实际科研问题选择、论证质量与假设修正，需另行验收。
