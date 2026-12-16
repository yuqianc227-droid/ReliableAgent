# 项目状态

## V0.4.0 — Native Tool Calling 与受控执行

- 开发基线为 `d031182`，本地 `main` 开发前干净。Python 3.12.16、OpenAI SDK 2.2.0 和 Pydantic 2.14.4。基线 36 项通过，V0.4.0 共 54 项离线测试通过，无新增依赖。
- 新增本地工具协议、注册表、严格参数验证、默认拒绝写入的执行器，以及可隔离的订单、商品和计算工具。工具 ID 去重范围为一个 Executor 实例，写入状态未知的调用不会自动重放。
- E16 离线故障注入 20/20 通过，Handler 调用 5 次，API 调用 0 次。E14、E15 已通过 Mock 验证，真实调用仍待手动运行。E14 计划 6 次，E15 计划 4–8 次。
- 本版交付范围为单次工具往返。后续 V0.5 的 Agent Loop、V0.6 的 τ²-Bench-Verified 接入和 SABER 复现仍待开发。

## V0.3.0 — Structured Output Pipeline

- 基线为本地 V0.2.2 提交 `84b419a`。开发前 22 项离线测试通过，当前共 36 项通过。使用 Conda `reliable-agent`、Python 3.12.16、OpenAI SDK 2.2.0、tiktoken 0.14.0 和 Pydantic 2.14.4，`pip check` 通过。
- `LLMClient` 支持可选 JSON Mode。`RetailIntent` 要求四字段齐全，严格限制类型、数量和额外字段。`StructuredOutputPipeline` 记录 API、结束状态、JSON 解析和 Schema 校验，并支持一次使用清理后错误的纠错。
- E13 的 A/B 初次尝试交替执行，C 引用 B 的初次尝试。逐次日志与汇总区分共享路径消耗和唯一 API 消耗，独立评估结构有效性与字段准确性。
- E12 已使用 Mock 完成。E13 通过离线路径、次数、去重、日志追加与脱敏检查，真实调用 0 次。计划 16–24 次，实际表现待手动运行。

## V0.2.2 — Lesson 02 请求前预算

### 实施报告（2026-12-13）

- Python 3.12.16，Conda 环境 `reliable-agent`，OpenAI SDK 2.2.0，tiktoken 0.14.0。
- Full History 与 Sliding Window 可选注入。旧调用默认保持全量历史；启用预算后，本地拒绝与实际 API 消耗分别统计。
- 本地基线为 GitHub V0.2.1 提交 `5999b7a2ab728f5b1f611ae51a074bc586fd7ab9`，V0.2.2 功能提交为 `e6e1ce2`。本地标签 `v0.2.2` 包含功能实现和本实施报告。`origin` 指向 [已有的 GitHub 仓库](https://github.com/yuqianc227-droid/ReliableAgent)。本轮提交与标签保留在本地。
- 从基线快照独立运行原有 9 项测试，全部通过。V0.2.2 共 22 项离线测试通过，语法编译和 `pip check` 也通过。
- E11 使用 23 条已记录真实请求，另有 1 条缺少 prompt Token。MAE 27.83 Token、MAPE 36.90%、最大绝对误差 156 Token、低估 0 条。结果追加在本地 `results/lesson02_calibration.jsonl`。
- E09 和 E05 已完成真实实验，本地日志各有 12 条成功 API 记录。E11 只读历史日志，不产生模型请求。

`ConversationManager.send()` 先通过 `ContextManager.build()` 构建候选消息，由 `TokenCounter.count_messages()` 估算输入。估算通过预算检查后，调用无状态的 `LLMClient.chat()`。滑动窗口在总输入预算和历史子预算内保留连续的最近完整轮次，只影响本次发送。预算超限记录为 `budget_rejected`，不消耗 API 用量。

E09 的六个固定样本均通过预算预检。全量策略保留 6 轮，滑动窗口保留 3 轮，早期关键信息被裁掉，近期关键信息得以保留。E05 的 12 个合成输入均通过预算预检。E11 没有观察到低估，但样本较少，无法用来保证未来请求的安全余量。命令和本地词表准备方法见 [README](README.md#lesson-02-请求前-token-预算)。

核对了三份历史实验日志的 SHA-256，确认文件内容与本轮开发前一致。词表、原始日志及校准产物均在 Git 忽略范围内。

## V0.2.1 — 真实实验补记

V0.2.1 已开展真实实验。本地 V0.2.1 上下文日志中 E06、E07、E08 合计 15 条成功 API 记录，交互日志有 4 条成功 API 记录。Lesson 01 日志有 4 条成功及 1 条失败。原始实验日志已保留。
