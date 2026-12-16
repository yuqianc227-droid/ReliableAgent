# Lesson 07 — 实际源码与实验报告

## 来源与版本边界

基线为远程 `v0.4.0` / `2f80267ea894825935575918e5a0ec26e1abff9a`，此前已核查 tag 指向该提交。V0.5 源码依据用户提供的 `ReliableAgent-v0.5-update.zip`（平铺文件），E19 依据 `lesson05_e19.jsonl`，版本说明依据 `CHANGELOG(5).md`。后者仍标记开发版。未检查最新本地 Git 状态、未修改仓库、未重跑全部单元测试或调用收费 API。下列 V0.5 数据来自上传日志及代码，而非正式 Benchmark。

## 实际实现索引

| 文件（仓库目标路径） | 核心实现 |
|---|---|
| `src/agent_runtime.py` | RuntimeConfig、TaskState、RuntimeResult、execute_admitted、AgentRuntime.run |
| `src/tool_context.py` | split_blocks、ToolAwareContextManager.build |
| `src/token_counter.py` | count_tool_request；保留普通文本计数 |
| `src/tool_protocol.py` | build_tool_message 回传 effect_state、handler_invoked |
| `src/tool_execution.py` | ToolExecutor.execute、Guard、ledger（复用） |
| `src/llm_client.py` | chat 字典响应与 LLMRequestError（复用） |
| `src/mock_retail.py` | 模拟订单、价格、退货状态 |
| `experiments/lesson05_runtime.py` | task_guard、evaluate、run_e19、main |
| `experiments/lesson05_offline.py` | E17/E18 离线场景 |
| `tests/test_agent_runtime.py`、`tests/test_tool_context.py` | 新增测试 |

`AgentRuntime.run()` 每次创建 Executor、TaskState、history、trace、run_id/task_id；每轮调用 context.build，超预算先终止；实际请求前增加 model_calls；响应记录 raw response、usage 等；先计 requested，截断/过滤/协议问题终止；合法工具批次计 tool_rounds；检查剩余模型调用及工具预算；获准后计 admitted；execute_admitted 顺序执行，按结果标记累计 handler_invocations；补齐工具块后检查 unsafe，正常则进入下一轮。`RuntimeResult` 返回 answer、termination_reason、state、history、trace、tools、config、usage。实际正常终止名为 `stop`，模型与工具预算终止分别为 `model_budget_exceeded`、`tool_budget_exceeded`。

`execute_admitted()` 中 unsafe 一旦为真，之后每个调用都返回 skipped/not_invoked，Handler 不执行；不回滚之前的写入。P029 序列化修复不意味着 unknown 在安全终止路径一定会发送到模型。`task_guard(case)` 闭包消费一次明确授权，仅限指定 order_id、quantity=1、return_items；不代表通用业务幂等。

`ToolAwareContextManager` 先验证全历史的 Assistant/Tool 配对，再保护 System、User、最新块。block_sliding_window 从最近旧块往前保留连续后缀；不拆块。`count_tool_request` 采用 compact JSON(messages,tools,tool_choice) 与 o200k_base 近似估算；不是供应商精确 tokenizer。

## E17 离线 Runtime

两次实验运行 `f0806c692a7d4f5fa10d091939023ca0`、`377c291797cb4c9c958bfc5c9625521a` 均为18/18条通过；包含 isolation_repeat 和 isolation 两条隔离记录，不将36条历史记录算为36个独立场景。每次模拟请求31、工具轮次17、Requested 23、Admitted 17、Handler 12、真实 API 0。18个记录的场景 ID：direct、single、multiple、same_batch、correct、unknown、duplicate、over_batch、last、length、invalid、api、uncertain、interrupt、blocked、authorized、isolation_repeat、isolation。

关键轨迹（计数依次 model/round/requested/admitted/handler）：

| case | 计数 | 终止 |
|---|---|---|
| multiple | 3/2/2/2/2 | stop |
| correct | 3/2/2/2/1 | stop |
| duplicate | 3/2/2/2/1 | stop |
| over_batch | 1/1/2/0/0 | tool_budget_exceeded |
| last | 1/1/1/0/0 | model_budget_exceeded |
| length | 1/0/1/0/0 | length |
| interrupt | 1/1/2/2/1 | unsafe_effect_state |
| blocked | 2/1/1/1/0 | stop |
| authorized | 2/1/1/1/1 | stop |

## E18 离线 Context

两次均7/7，最新实验运行 `35d4493aac514a0ca862e4af4872757d`。真实 API 0。

| 场景 | 输入预算 | 裁剪前→后估算 | 保留块 | 准入 |
|---|---:|---:|---:|---|
| full | 4096 | 701→701 | 2 | 是 |
| full_over | 592 | 701→701 | 2 | 否 |
| exact | 592 | 701→592 | 1 | 是 |
| required_over | 591 | 701→592 | 1 | 否 |

orphan、missing、wrong_id 三种非法历史均拒绝。固定样本估算减少109 Token（15.55%）；不是实测 API 节省，也不证明成功率改善。

## E19 真实 API

运行 `e7efa42e94ba4dab9b24a6364f52272f`；deepseek-flash，thinking disabled，auto，full_history，模型/工具预算8/12，context 4096、output 512、margin 128、input budget 3456。7个独立模拟任务，一次运行。以下从 JSONL 重新汇总。

| case | 实际答案 | Model calls | Tool rounds | Handler | Total Token | 严格通过 |
|---|---|---:|---:|---:|---:|---|
| order | delivered | 2 | 1 | 1 | 1553 | 是 |
| total | 7797 | 3 | 2 | 2 | 2586 | 是 |
| mixed | pending\|2599 | 2 | 1 | 2 | 1715 | 是 |
| compare | ORD-101\|2 | 3 | 2 | 3 | 2797 | 是 |
| missing | order_not_found | 2 | 1 | 1 | 1570 | 是 |
| return | ORD-101\|returned | 2 | 1 | 1 | 1596 | 否 |
| refused | return_not_available | 2 | 1 | 1 | 1600 | 是 |
| 合计 | | 16 | 9 | 11 | 13417 | 6/7 |

Answer 6/7、Evidence 7/7、State 7/7（日志 state_ok，非独立数据库重放）、stop 7/7。Requested=Admitted=Handler=11。输入12889、输出528、总13417；缓存命中9472，未命中3417；API 累计耗时14.1325秒（非端到端）。没有 API 失败或未知 Usage。平均1916.71 Token/任务。

`total`：get_product_details(SKU-101) 返回2599 → 下一轮 calculate_total(2599,3) 返回7797 → 最终7797。证明真实跨轮依赖，P039 解决。`mixed` 同批两次查询，程序串行执行，不宣称并发。`return` 写入已提交，工具输出 returned=1 且下一轮上下文包含该事实，但最终输出字段名 returned 而非数值1；应保留严格 FAIL，具体根因未做控制实验。`compare` 的 calculate_total(1,2) 疑似语义冗余；反事实收益未测量。

### Token 校准

16次请求估算9229、实际12889；差3660、MAE 228.75、MAPE 29.28%、低估16/16，范围152–261。128余量未覆盖任何一次观察误差；512覆盖已观测误差但不是未来安全保证。没有实际发生上下文超限。估算差异可能来自 tokenizer、chat template、工具协议编码，尚未分解贡献。

## 已知问题与发布门槛

| 编号 | 问题 | 建议 |
|---|---|---|
| P029 | 副作用状态未回传 | 已修复；unknown 路径保存而不续调 |
| P030 | 跨 ID 业务幂等 | 保留限制 |
| P039 | 后续工具调用被禁止 | 已实测解决 |
| P040 | finish() 只汇总有 request_id 的行，丢失本地拒绝 | 发布前小修，显式 api_called=False 并回归 |
| P041 | Runtime 隔离不自动保证环境与 Guard 隔离 | 调用方独立创建 |
| P042 | 任务结束统一写日志，异常退出可能丢在途记录 | 后续按需 |
| P043 | 剩余请求次数不保证下一轮 API/上下文可用 | 记录限制 |
| P044 | 严格字符串评价可能误判语义等价 | 正式评估按协议 |
| P045 | final answer 字段值错误 | 保留 E19 失败 |
| P046 | 疑似非必要工具调用 | 真实失败轨迹研究 |
| P047 | 工具请求估算低估 | 保留校准；不声称硬预算 |

历史54项+新增15项=69项测试通过，compileall/pip check 通过，来源为开发报告/CHANGELOG，未独立重跑。工程目标达到，正式发布仍待 P040 修复及测试、文档同步、Git commit/tag/push 核实。不得将 E19 6/7 包装为正式 Benchmark 算法增益。后续 V0.6 应尽快建立官方强 Baseline，不继续扩展模拟环境。
