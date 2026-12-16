# ReliableAgent — V0.4.0

一个用于学习大模型 API 的最小实验：使用 OpenAI Python SDK 的 Chat Completions 接口访问 DeepSeek，并把每次实际请求的结果追加到本地 JSONL 文件。

## Lesson 01 环境与运行（PowerShell）

推荐使用 Conda 和 Python 3.12，以及有权使用的 DeepSeek API Key。首次在项目根目录运行（已有 `reliable-agent` 环境时跳过 `conda create`）：

```powershell
conda create -n reliable-agent python=3.12 pip
conda activate reliable-agent
python --version
python -m pip install -r requirements.txt
$env:DEEPSEEK_API_KEY = "在此填写你自己的密钥"
python experiments/lesson01_api.py
```

后续打开终端时，只需执行 `conda activate reliable-agent`，并重新设置当前终端的 API Key 环境变量。若 PowerShell 提示无法使用 `conda activate`，可以在 Conda 可用的终端运行 `conda init powershell`，关闭并重新打开 PowerShell。

也可以配置自定义输入、输出上限和模型：

```powershell
python experiments/lesson01_api.py --user "退货需要满足什么条件？" --max-tokens 128 --model deepseek-flash
```
`.env.example` 只展示变量名称；程序直接读取环境变量，不会自动加载 `.env`。请勿将真实密钥写入文件或分享终端历史。模型默认值按课程要求设置为 `deepseek-flash`；能否调用取决于服务端当前提供的模型和账户权限，可通过 `--model` 修改。

## 结果与限制

请求使用 60 秒超时、不自动重试、非流式输出并显式关闭思考模式。终端显示 SDK 返回的完整响应结构；结果追加到 `results/lesson01_api.jsonl`。记录包含 UTC 时间、请求参数、输入、输出、响应标识、结束原因、耗时、状态及服务端返回的完整 usage 字段（包括可能存在的缓存 Token 字段）。失败记录只包含错误类型和耗时，不伪造输出；缺少密钥时不会发起请求，也不会创建实验记录。

实验记录包含输入和模型输出，请避免输入敏感信息；记录文件已被 Git 忽略。JSONL 文件不会自动轮转，终端可能显示服务端响应中的内容。

## Lesson 02 多轮对话与会话实验

进入项目目录，激活 `reliable-agent` 并按上文配置 `DEEPSEEK_API_KEY`。以下命令会向 DeepSeek 发送真实请求，默认使用 `deepseek-flash`，输出预算为 512 Token。

```powershell
python experiments/lesson02_chat.py --model deepseek-flash --max-tokens 512
```

输入普通文本开始对话。`/switch SESSION_ID` 切换或创建会话，`/usage` 查看当前会话用量，`/clear` 重置当前会话的历史和累计用量，`/exit` 退出。会话随进程退出而结束，请求记录保留在 `results/lesson02_chat.jsonl`。

```powershell
python experiments/lesson02_context.py --experiment E06 --max-tokens 512
python experiments/lesson02_context.py --experiment E07 --max-tokens 512
python experiments/lesson02_context.py --experiment E08 --max-tokens 512
```

- E06 对 3 个虚构订单分别测试无历史和全历史，交替调整配对顺序，共 6 次请求。使用订单号匹配和精确 `UNKNOWN` 匹配评估结果。
- E07 使用固定轨迹测试 0 到 4 轮历史，共 5 次请求。每次记录服务端返回的用量及本次运行的累计已知用量。固定历史不计作额外请求。
- E08 让两个会话在同一个客户端上交替写入和查询订单号，共 4 次请求。写入检查消息隔离和提交，查询还检查自己的订单号是否出现在输出中。写入未提交时，后续查询会如实记录缺少历史。

实验记录追加到 `results/lesson02_context.jsonl`，按 `run_id` 区分运行。`status` 表示 API 请求状态，`context_committed` 表示是否追加了 User/Assistant 轮次，`evaluation` 保存实验判断。只有 `finish_reason=stop` 且回答含非空白文本才提交。失败、截断、空响应仍留有请求记录。已返回的用量始终纳入累计，每项分别列出 `known_sum` 和 `unknown_requests`，全部未知时 `known_sum` 为 `null`。真实日志带 `request_source=api`，离线测试仅使用内存或临时文件。

当前每次请求发送完整历史，长会话可能增加费用、延迟，或达到服务端的上下文上限。订单号匹配只衡量这些固定样本的召回。请求记录包含输入和输出，请勿在对话中输入敏感数据。

```powershell
python -m unittest discover -s tests -v
python -m compileall -q src experiments tests learn
```

## Lesson 02 请求前 Token 预算

普通对话命令和 E06、E07、E08 沿用全量历史，不加载词表、不执行预算检查。
使用任意预算或策略参数时启用本地检查。预算实验和启用预算的对话需要先准备本地词表。

```powershell
conda activate reliable-agent
python -m pip install -r requirements.txt
Invoke-WebRequest -Uri 'https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken' -OutFile 'results/o200k_base.tiktoken'
```

[DeepSeek Token 用量文档](https://api-docs.deepseek.com/zh-cn/quick_start/token_usage/)提供了离线 V4 示例包。检查到示例使用 Transformers 和 `trust_remote_code=True`，且包内未说明与当前 Flash 服务端消息模板的对应关系。本项目沿用已在 Conda 环境验证的 `tiktoken==0.14.0`，以 `o200k_base` 估算角色与正文，每条消息另加 4 Token、每个请求另加 2 Token。词表在本地做哈希校验，计数无需联网。更换模型依然使用同一通用估算器，启用时会提示限制，实际用量以 API 的 `usage` 为准。

```powershell
python experiments/lesson02_chat.py --context-strategy full_history --context-limit 4096 --max-tokens 512 --safety-margin 128
python experiments/lesson02_chat.py --context-strategy sliding_window --context-limit 4096 --max-tokens 512 --safety-margin 128 --history-budget 512
```

输入预算等于上下文容量减去输出预算和安全余量，以上数值是人为设定的实验容量。Full History 超限时直接拒绝。Sliding Window 只取从最近往前连续且能放入两个预算的完整轮次，保留系统指令和当前输入。原始会话历史保留，已消耗用量不会随裁剪减少。拒绝记录为 `budget_rejected`、`api_called=false`，计入 `local_rejections`。`request_count` 和未知用量计数只统计实际 API 尝试。对于无预算的旧调用，`context` 为 null。

```powershell
python experiments/lesson02_budget.py --experiment E11
python experiments/lesson02_budget.py --experiment E09 --max-tokens 512
python experiments/lesson02_cache.py --max-tokens 128
```

| 实验 | 计划 API 调用 | 本地结果文件 |
|---|---:|---|
| E11 历史日志校准 | 0 | `results/lesson02_calibration.jsonl`，逐样本误差与摘要 |
| E09 六个样本、两种策略 | 12 | `results/lesson02_budget.jsonl`，分类汇总另存 `results/lesson02_budget_summary.jsonl` |
| E05 四组、每组三次 | 12 | `results/lesson02_cache.jsonl`，含组内次序和相邻请求实际开始间隔 |

E09 在首个请求前检查每个样本的预期裁剪和信息可见性，并用固定 case ID 关联原始测试数据。它衡量虚构订单号与赠品约束的提取、拒答和编造情况。E05 观察服务端返回的缓存 Token 和耗时，组间仍可能受到服务端已有缓存影响，命中率本身无法说明延迟变化。E09、E05 需手动运行并配置已授权的 DeepSeek API Key。

已运行 E11，纳入 23 条，因缺少 prompt Token 排除 1 条。MAE 为 27.83 Token，MAPE 为 36.90%，最大绝对误差 156 Token，低估 0 条。128 Token 安全余量覆盖了这批样本中观察到的低估，但无法由这批小样本确认未来余量。最大误差来自高估，意味着预算检查也可能过于保守。E09 和 E05 后续均已真实运行，各有 12 条 API 成功记录。

## Lesson 03 结构化输出

`RetailIntent` 是教学用的电商意图模型。四个字段均须存在。`operation` 接受指定枚举，其他三个字段允许显式 `null`。非空数量须为正整数，布尔值与整数分别校验。订单号经 `str.strip()` 判断是否为空白，已填写的原文不裁剪。额外字段会导致校验失败。

`LLMClient.chat(..., json_mode=True)` 启用 Chat Completions 的 JSON Mode。`StructuredOutputPipeline` 先检查结束原因和内容，再解析 JSON、拒绝重复键和非标准常量、检查根对象并执行 Pydantic V2 严格校验。校验反馈只包含固定提示、允许的字段名和错误类型，不回传原始错误值。空响应、JSON 错误和 Schema 错误可额外纠错一次。API 失败、截断或结构通过后的语义错误不触发纠错。

```powershell
conda activate reliable-agent
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python experiments/lesson03_structured.py --model deepseek-flash --max-tokens 512
```

最后一条命令需要配置 `DEEPSEEK_API_KEY`，会发起 **16–24 次**真实请求。E13 的 8 个合成任务按样本交替运行普通 Prompt（A）和 JSON Mode（B）。C 复用 B 的初次尝试，只对可纠错错误发起一次额外请求。标准答案只用于独立评估。

单次请求和策略路径追加到 `results/lesson03_structured.jsonl`，汇总追加到 `results/lesson03_structured_summary.jsonl`。每次真实调用仅存一条 `attempt`，`path` 引用初次、修复和最终尝试的 ID。分策略消耗包含各路径使用的尝试，所以 B 和 C 的路径总量不能相加作为实际支出。去重消耗以真实请求单计，未知用量单独计数。API 耗时来自客户端，路径耗时为该路径各尝试总耗时之和，包含本地校验，不含其他策略的等待。

策略的最终 API、JSON、Schema、单字段及任务成功率均以每组全部 8 个计划样本为分母。语义错误比例仅以最终通过 Schema 的样本为分母，纠错恢复率以实际触发的修复为分母。分母为零时比率记录为 `null`。任务成功仅表示四个字段与合成标签严格匹配。

## Lesson 04 原生工具调用与受控执行

`LLMClient.chat(..., tools=registry.schemas(), tool_choice="auto")` 使用非思考模式发送原生工具定义。JSON Mode 单独使用。工具请求返回保留原始参数字符串的 `ToolCall`、可用的 Assistant 消息以及协议错误信息。只有正常以 `tool_calls` 结束并通过整批协议校验的响应才进入执行，截断或不完整的调用只用于诊断。普通文本与 JSON Mode 的默认接口兼容。[DeepSeek Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/) · [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/)

开发者使用 `ToolRegistry.register(ToolDefinition(...))` 显式注册工具。`ToolExecutor.execute_batch(calls)` 先验证整批 ID，再逐个查找、解析严格 JSON、校验参数、判断授权并执行。`build_tool_round(content, calls, results)` 按 ID 构造一条 Assistant 消息和每个调用的一条工具结果。模型可见内容使用精简状态与安全输出，内部记录另存校验与执行信息。

模拟环境提供订单、商品与整数分金额查询，还有默认禁用的 `return_items`。E14 和 E15 的注册表只包含只读和无状态工具。调用 ID 只在一个 Executor 实例内去重，同 ID 的不同工具名或不同原始参数字符串按冲突处理。没有可靠的写入证据时记为 `unknown`，重复 ID 不会再次调用 Handler。该机制仅覆盖当前进程内的执行会话，按不同 ID 提交的重复业务请求需要未来单独处理。

```powershell
conda activate reliable-agent
python -m unittest discover -s tests -v
python experiments/lesson04_tools.py --experiment E16
python experiments/lesson04_tools.py --experiment E14 --model deepseek-flash --max-tokens 512
python experiments/lesson04_tools.py --experiment E15 --model deepseek-flash --max-tokens 512
```

E16 无需 API Key，故障数据和检查结果追加到 `results/lesson04_faults.jsonl`。E14、E15 需要已授权的 `DEEPSEEK_API_KEY`。E14 固定 6 次模型请求，只评估选择与参数，不执行工具。普通问候要求直接问候，缺订单号要求直接询问；多订单查询允许调换调用顺序，工具名及参数必须完整匹配。E15 有 4 个用例，每个用例最多一批工具和一次最终回答，合计 4–8 次请求。后续请求使用 `tool_choice="none"`，最终答案同时对照预期目标和实际工具返回。

E14、E15 的请求与用例评估追加到 `results/lesson04_tools.jsonl`。`request` 记录包含唯一 `request_id`、模型与请求配置、原始 Tool Call、usage 和 API 耗时。`case` 引用请求 ID，记录校验后参数、执行状态、`handler_invoked`、`effect_state`、工具耗时、发给模型的工具消息及评估结果。三项实验的统计追加到 `results/lesson04_tools_summary.jsonl`。选择与任务指标按用例计，参数指标按生成调用计，API 请求、逻辑路径和工具调用各自计数。缺失用量保留为未知。

V0.4.0 阶段验收结果如下。在线数据按唯一 `request_id` 统计。

| 实验 | 真实请求 | 通过用例 | Handler 执行 | 输入 Token | 输出 Token | 总 Token | API 耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E14 | 6 | 6/6 | 0 | 3,356 | 262 | 3,618 | 7.41 秒 |
| E15 | 8 | 4/4 | 4 | 3,102 | 204 | 3,306 | 7.69 秒 |
| 合计 | 14 | 10/10 | 4 | 6,458 | 466 | 6,924 | 约 15.1 秒 |

E14 的 5 个候选调用全部通过 JSON 解析、Schema 校验和参数语义检查。E16 每次均通过 20/20 个场景，执行 5 次 Handler，发起 0 次 API 请求。两次历史运行复用了同一组故障场景。上述结果只用于工程正确性验收，不作为正式 Benchmark 的算法优化成果。已知问题与 V0.5 计划见 [项目状态](PROJECT_STATUS.md#已知问题)。
