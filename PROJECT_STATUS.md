# 项目状态

## V0.4.0 — Native Tool Calling 与受控执行

- 开发基线为 `d031182`，本地 `main` 开发前干净。Python 3.12.16、OpenAI SDK 2.2.0 和 Pydantic 2.14.4。基线 36 项通过，V0.4.0 共 54 项离线测试通过，无新增依赖。
- 新增本地工具协议、注册表、严格参数验证、默认拒绝写入的执行器，以及可隔离的订单、商品和计算工具。工具 ID 去重范围为一个 Executor 实例，写入状态未知的调用不会自动重放。
- E14 实测 6 次 API 请求，6/6 用例通过，5/5 候选调用全部通过 JSON、Schema 和参数语义校验，Handler 执行 0 次。输入 3,356、输出 262、总计 3,618 Token，累计 API 耗时 7.409 秒。
- E15 实测 8 次 API 请求，4/4 用例通过，Handler 执行 4 次。输入 3,102、输出 204、总计 3,306 Token，累计 API 耗时 7.691 秒。
- E14、E15 合计 14 次唯一真实请求、6,924 Token、15.100 秒。E14 运行 ID 为 `98343b3668f9454b927c9d929475b642`，E15 为 `38accce686064117a5ac69b8caca93fd`。数据来自本地 `results/lesson04_tools.jsonl`、`results/lesson04_tools_summary.jsonl`。
- E16 的两个历史运行包含完全相同的 20 个用例 ID，每次均为 20/20 通过、5 次 Handler 和 0 次 API。按 20 个独立场景计数。明细保留在本地 `results/lesson04_faults.jsonl`。
- 本次归档重跑 54 项离线测试，全部通过，`compileall -q src experiments tests` 和 `pip check` 通过。本次归档未请求模型。以上结果用于工程正确性验收，未衡量正式 Benchmark 上的算法收益。

### 已知问题

| 编号 | 状态与影响 |
| --- | --- |
| P029 | 发给模型的工具消息未包含 `effect_state`。V0.5 启用自主写入前须让模型区分写入未发生、已发生和状态未知。 |
| P030 | 调用 ID 去重只覆盖单个 Executor。不同调用 ID 仍可能提交同一业务操作，业务幂等性有待单独设计。 |
| P031 | E14 的问候和缺订单号用例使用较宽松的文本匹配规则。 |
| P032 | E14 的多订单用例要求同批返回工具调用，未评价跨轮收集同等信息的路径。 |
| P033 | 在线日志记录工具名，未保存完整 Tool Schema 快照。 |
| P034 | 实验退出码主要反映 API 异常。自动验收仍需检查汇总中的用例结果。 |
| P035 | 已解决。已找到并核验 E14、E15 真实实验日志。 |
| P036 | 合成任务可能存在天花板效应。少量用例全通过时，难以区分不同实现的真实能力。 |
| P037 | E15 初次请求输入合计 2,403 Token，后续请求合计 699 Token。已观察到下降，原因尚未验证。 |
| P038 | 完整工具定义可能增加上下文开销，实际增量尚未单独测量。 |
| P039 | E15 的后续请求使用 `tool_choice=none`，只验证一次工具往返。 |

V0.5 从有界 Agent Loop 和只读路径开始。自主写入以解决 P029、明确授权与处理未知副作用为前提，P030 继续作为业务幂等性边界单独跟踪。τ²-Bench-Verified 接入及 SABER 复现留给后续阶段。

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
