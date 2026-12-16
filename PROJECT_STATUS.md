# 项目状态

## V0.5.0 — Lesson 07 最终验收报告

2026-12-17 完成归档。已完成源码审查和真实实验，发布回归只运行离线验证。三份[学习档案](docs/lesson07/)保留审查时点的结论，以下为最终状态。

2026-12-16 开发前工作区干净，本地 main、GitHub main 与 v0.4.0 注释标签均指向 `2f80267ea894825935575918e5a0ec26e1abff9a`。Conda reliable-agent 使用 Python 3.12.16、OpenAI 2.2.0、Pydantic 2.14.4 和 tiktoken 0.14.0。无新增依赖。

| 检查 | 结果 |
| --- | --- |
| unittest | 基线 54/54，开发后 69/69，修复 P040 后 70/70 |
| compileall、pip check | 退出码均为 0 |
| E17 | 三次均 18/18，含一次隔离性复跑。发布批次 `f50ef054e3e04b4f823427884596316e` |
| E18 | 三次均 7/7。发布批次 `97548bd3999d4f5fb1e7ce24ce2e3d95` |
| E19 | 严格通过 6/7，批次 `e7efa42e94ba4dab9b24a6364f52272f`。仅核查历史日志 |

按本地 `results/lesson05_e*.jsonl` 的实验批次分别复核。E17 每次模拟请求 31 次、合法工具轮次 17、候选 23、准入 17、Handler 执行 12 次。E18 的 exact 样本从 701 降至 592，减少 109 Token（15.55%），属于本地估算。两项均为零真实请求，重复运行不增加独立场景数。

E19 答案正确 6/7，工具证据 7/7，环境状态 7/7（日志中的 state_ok）。16 个唯一请求、9 个工具轮次、候选/准入/执行各 11。输入 12,889、输出 528、总计 13,417 Token，逐请求 API 耗时合计 14.133 秒。唯一失败为 return，实际写入已提交，预期 `ORD-101|1`，返回 `ORD-101|returned`。保持 FAIL 和原判分。以上合成任务仅验证工程行为，不代表正式 Benchmark 收益。

按发送前的 estimated_input_tokens_after 与实际 prompt_tokens 配对。16/16 低估，MAE 228.75 Token，按各请求实际输入作分母的 MAPE 为 29.28%，最大低估 261 Token。默认安全余量 128 不足，本次未调整预算。

### Lesson 07 问题跟踪

| 编号 | 发布状态 |
| --- | --- |
| P029 | 已修复。工具消息包含副作用状态与 Handler 执行标志，未知写入安全终止。 |
| P030 | 仍开放。不同 Call ID 可指向同一业务操作，任务内去重不提供业务幂等性。 |
| P039 | 已验证。E19 的 total 先查得 2599，再跨轮计算 3 件共 7797。 |
| P040 | 已修复。完整 Trace 参与汇总，本地拒绝标记 api_called=False。首次拒绝、一次已知消耗后的拒绝均验证通过，不增加 API 次数或未知用量。 |
| P041 | 任务独立执行器无法隔离共享业务环境与 Guard，调用方须独立创建。 |
| P042 | 任务结束时统一写日志，进程中断可能丢失在途记录。 |
| P043 | 剩余请求次数不能保证下一轮上下文容量或服务可用性。 |
| P044 | 严格字符串比较可能拒绝语义等价的答案。 |
| P045 | return 最终输出字段名代替数值，原因未通过控制实验确认。 |
| P046 | compare 中 calculate_total(1, 2) 可能冗余，尚无反事实验证。 |
| P047 | 工具请求估算系统性偏低，现有余量无法保证请求满足服务端限制。 |

### 调用链与状态

`experiments/lesson05_runtime.py` 负责 CLI、追加脱敏日志和 E19 独立判分。为隔离脚本化响应和真实入口，将 E17/E18 固定场景放在 `experiments/lesson05_offline.py`，供 unittest 和 CLI 复用。文件前缀沿用开发任务给出的版本编号，课程为 Lesson 07。

1. `src/agent_runtime.py` 中的 `AgentRuntime(client, registry, context_manager, config=None, guard=...)` 每次 `run(system_prompt, user_input)` 新建 TaskState、消息历史和 ToolExecutor。注册表绑定的业务环境与 Guard 由调用方提供，独立实验任务各自创建 MockRetail 和授权。
2. `RuntimeConfig(8, 12, 512)` 分别限制模型请求、获准调用和输出。先检查模型余额，再由 `src/tool_context.py` 的 `ToolAwareContextManager.build(history, tools, max_output_tokens=...)` 返回请求副本与预算元数据。本地拒绝没有请求 ID，不计入未知消耗。
3. 调用 `LLMClient.chat` 前递增 `model_calls`，失败也计数。每次使用 auto。解析出的候选累加到 `requested_tool_calls`，含后续被拒的候选。结束原因与协议一致且整批合法后才递增 `tool_rounds`。若没有后续模型机会或工具余额不足，则整批拒绝。
4. 整批准入后 `admitted_tool_calls` 增加批次长度，含后来跳过的项。`execute_admitted` 串行调用同一个 `ToolExecutor.execute`，按实际 `handler_invoked` 累计 `handler_invocations`。参数、未知工具和业务错误均回传。未知副作用立即停止，剩余 ID 补齐 skipped/not_invoked，保存完整消息块并以 unsafe_effect_state 终止。
5. `RuntimeResult` 返回答案、终止原因、计数、原始历史、逐轮 Trace、Schema、预算和累计用量。stop 仅说明模型正常结束。API 错误、截断、过滤、空响应和协议错误终止，不自动重试。判分由实验层单独完成。

### 上下文与验证边界

`split_blocks` 在裁剪前按顺序核对每个 Assistant 调用和全部 Tool 结果，拒绝孤立、缺失、重复或错配的批次内 ID。最新块不占旧块子预算，仍受总输入上限约束。全量策略不降级。裁剪仅影响请求副本，完整历史和 Trace 保留。`src/token_counter.py` 的 `count_tool_request` 用 o200k_base 对 messages、tools 和 tool_choice 的紧凑 JSON 计数，包含 null、ID、参数和结果。服务端模板未知，估算不能替代实际 Usage。原 count_messages 和普通会话路径未修改。

`tests/test_agent_runtime.py` 覆盖计数、错误、写入保护、去重、Trace 和评分证据。`tests/test_tool_context.py` 验证完整负载、连续后缀、嵌套副本和非法历史。未接入 Benchmark 或 SABER。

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
| P029 | V0.5 开发版已修复。工具消息包含 `effect_state` 和 `handler_invoked`，沿用原有脱敏。未知写入仅保存消息，不再请求模型。 |
| P030 | 调用 ID 去重只覆盖单个 Executor。不同调用 ID 仍可能提交同一业务操作，业务幂等性有待单独设计。 |
| P031 | E14 的问候和缺订单号用例使用较宽松的文本匹配规则。 |
| P032 | E14 的多订单用例要求同批返回工具调用，未评价跨轮收集同等信息的路径。 |
| P033 | 在线日志记录工具名，未保存完整 Tool Schema 快照。 |
| P034 | 实验退出码主要反映 API 异常。自动验收仍需检查汇总中的用例结果。 |
| P035 | 已解决。已找到并核验 E14、E15 真实实验日志。 |
| P036 | 合成任务可能存在天花板效应。少量用例全通过时，难以区分不同实现的真实能力。 |
| P037 | E15 初次请求输入合计 2,403 Token，后续请求合计 699 Token。已观察到下降，原因尚未验证。 |
| P038 | 完整工具定义可能增加上下文开销，实际增量尚未单独测量。 |
| P039 | E15 的后续请求使用 `tool_choice=none`，只验证一次工具往返。V0.5.0 已通过 E19 验证跨轮调用。 |

以上问题源于 V0.4 实验。V0.5 的新 Trace 保存完整工具定义，旧日志保持原样。τ²-Bench-Verified 接入及 SABER 复现留给后续阶段。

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
