# Lesson 07 — Agent Loop & Runtime 知识学习报告

对应 ReliableAgent V0.5.0 开发版；课程 7.1–7.4。目标是建立最小可用、可控、可观测的工具调用 Runtime，随后转入正式 Benchmark，而非继续堆叠基础设施。

## 7.1 Agent Loop、ReAct、终止机制

V0.4 的 E15 只允许一次工具往返（第二次请求 `tool_choice=none`），暴露 P039。V0.5 采用 Native Tool Calling 循环：模型根据当前上下文提出动作，Runtime 检查响应与预算，Executor 校验并执行，完整 Assistant/Tool 消息块进入历史，模型再次决策。与固定 Workflow 不同，动作路径由运行时模型决策提出；与经典显式 ReAct 不同，不要求输出 Thought。模型内部推理并非可直接观测的执行证据。

```text
LLM decision → response validation → budget admission → Executor/Guard
     ↑                                                     ↓
     └────────────── context ← complete tool block ← result ┘
```

LLM 提出动作；Runtime 控制生命周期；Executor 负责工具白名单、参数、Guard、Handler；Environment 保存真实业务状态；Evaluator 判定任务目标。模型正常停止、模型声称成功、任务真实成功是三种不同概念。Benchmark 隐藏答案不能进入运行时。

响应控制：`stop` 加非空文本且无调用可正常结束；`tool_calls` 加完整批次才进入准入；`length` 禁止执行，即使局部参数恰好能解析；空响应、协议异常、过滤及 API 失败明确终止。普通参数错误属于合法工具请求的执行失败，可回传模型有限纠正，不等于整个响应协议非法。

## 7.2 Task State、Tool-aware Context 与预算

| 状态 | 管理者 | 例子 |
|---|---|---|
| Conversation | 历史管理 | 原始用户消息和完整交互 |
| Context | ContextManager | 本轮实际发送的消息 |
| Runtime | TaskState | 计数、预算及终止结果 |
| Tool execution | Executor | Call ID ledger |
| Environment | 业务环境 | 订单退货数量 |
| Evaluation | Evaluator | 答案、证据和业务状态评分 |

历史裁剪不返还已经消耗的资源。模型请求失败也可能产生未知用量。任务内复用一个 Executor，任务间重新创建；外部 Environment 与带状态的 Guard 仍需独立构造。

实际计数定义：Model Calls 为已发起的请求尝试；Tool Rounds 为协议合法的工具响应轮次（包括随后被预算拒绝）；Requested 为解析到的候选数；Admitted 为整批通过准入的调用数；Handler Invocations 为真正进入 Handler 的次数。V0.5 无内部 Handler 重试，满足 `handler <= admitted <= requested`、`admitted <= tool_budget`、`model_calls <= model_budget`。准入不是执行成功，也不提供业务原子性。

### 消息块与语义约束

一个 Assistant 的所有 Tool Calls 与匹配的 Tool Messages 构成不可拆分块；删除部分结果可能导致 API 协议错误。按完整旧块裁剪只能保证结构完整，不能保证重要事实仍存在。保留 System、原始 User 与最新完整工具块；必要内容超限则终止。完整历史与 Trace 不受裁剪影响。

### 预算选型

请求前检查模型次数和输入估算；工具前检查整批准入和后续模型调用机会。最后一轮保留 `auto`，若仍提出动作则拒绝执行，明确记录预算终止。不强制模型在任务未完成时声称完成。模型请求机会不代表下一次请求一定成功（可能超上下文或 API 失败）。

本地上下文估算需要包含 Tool Schema、ID、参数及结果等。`input_budget=context_limit-max_output_tokens-safety_margin`。本地估算与服务端实际 Usage 分开，未知 Usage 不等于零。总 Token 的预检查仍受估算误差影响，不能声称严格硬预算。V0.5 不增加通用总费用/自适应预算系统。

## 7.3 可靠性设计与架构选型

- 复用已有 LLMClient、ToolExecutor、MockRetail；增加 AgentRuntime、ToolAwareContextManager，不强行继承普通 ConversationManager。
- 修复 P029：工具消息携带 `effect_state` 和 `handler_invoked`。`not_invoked` 未进入 Handler，`not_applicable` 只读，`committed` 已提交，`no_effect` 无写入，`unknown` 不确定。
- Fail-closed：出现 unknown 后停止剩余 Handler，生成 skipped/not_invoked 结果以保持消息块完整，终止任务；不自动重试。不回滚此前已发生的写入。Call ID 去重不等于业务幂等性（P030）。
- 未来可研究状态核对、业务幂等键、事务/补偿以及人工介入；这些不是本版已实现功能。
- 不提前实现 SABER、Planning、Reflection 或风险评分。先取得官方强 Baseline 和真实失败轨迹，再选择优化方向。

## 7.4 研究与面试要点

E19 的严格任务成功由 answer、evidence、state 三者联合决定。结构合法不保证语义正确；工具成功不代表工具必要；最终字段错误不应靠修改评分抹除。固定任务可考虑确定性字段提取；通用任务可比较 Prompt、Structured Output、Verifier、有限修复，须测量成本和误判。正式研究要求相同任务、模型、预算协议，保留测试集，报告成功率、违规、成本、延迟以及配对统计与消融。7 个合成任务的一次结果不能推广为通用能力。

本报告基于本对话 Lesson 07 教学、专项考核及 V0.5 更新包；实际源码与实验数值另见 `../05_source_code/lesson07_source_and_experiments.md`。
