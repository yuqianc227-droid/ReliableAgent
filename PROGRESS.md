# PROGRESS.md — ReliableAgent 2.0 共享状态黑板（Codex ↔ Gemini 交接总线）

> **使用说明**：本地 Codex 每完成一个 Milestone 或后台跑批，自动追加更新本文件；用户直接将本文件上传/粘贴给 Gemini 网页端（Chat mode 做面试官复盘，Task mode 做卡点调研）。

## 当前总览
- **项目名称**：ReliableAgent 2.0
- **当前阶段**：Milestone 1 已完成；CRM-Agent-Bench customer_support 20 题 Dev 校准 Pass^1=50%，Airline=90%，MCPMark=30%。Milestone 2 已完成（GPuHome 10×2 C0 对照，40 请求）；Milestone 3 尚未获授权启动。
- **累计 API 费用本地估算**：¥3.242761（含 M2 未知用量保守预留）；智川云实际扣费尚未从 usage log 复核。
- **里程碑清单**：
- [x] Milestone 1 (Day 1–2): 冻结 V0.6 + Airline / MCPMark Pilot；CRM fallback 20 题 Dev 校准 Pass^1=50%
- [x] Milestone 2 (Day 3–4): GatedAgent 无侵入包装 + C0 等价自检 + 30 组故障注入 + GPuHome 10×2 对照
- [ ] Milestone 3 (Day 5–6): 6 维风险路由器 + Tier 1/2/3 + CacheHygiene Dev 冒烟
- [ ] Milestone 4 (Day 7–9): 7 组全量对照与消融实验
- [ ] Milestone 5 (Day 10–11): 30 难题 Pass^4 复测 + Retail 零回归 + 95% CI 统计
- [ ] Milestone 6 (Day 12): 封版 v2.0.0 Tag 与简历交付

---

## Milestone 记录模板（Codex 每次跑完自动追加在下方）

### [Milestone X] 日期 / `run_id` / `git_commit`
- **本次耗时与成本**：`XX 分钟` | `¥X.XX`
- **核心改动文件**：
  - `path/to/file.py` (L10–L85)：简要说明
- **核心指标主表**：
  | 实验组 | 核心指标 1 | 核心指标 2 | 成本 / Token | 备注 |
  | :--- | :--- | :--- | :--- | :--- |
  | Vanilla | - | - | - | - |
- **Top 3 Bad Cases**：
  1. `task_id=xxx`：现象 + 初步归因
- **待 Gemini 协助排查/调研的卡点**：
  - （例如：某组消融负收益的原因、最新论文排障思路等）

### [Milestone 1 · Step 1–2] 2026-12-19 / `m1_airline_pilot`、`m1_mcpmark_dry_pilot` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **基线与冻结**：`v0.6-baseline` 标签和 `feat/v2-adaptive-harness` 分支均已存在，指向同一提交。`src/`、V0.6 Retail 脚本、配置、协议及固定 τ² 上游跟踪文件均无改动。项目新增适配器、测试、实验档案尚未提交。原有 7 个未追踪文件已提示并保留。
- **本次耗时与成本**：Airline 官方执行链路的 3 个模拟任务耗时合计约 0.19 秒（不含约 10 秒的环境加载与验证）；真实 API 请求数 0，实付 **¥0.00**。模型调用探针模拟的失败请求全额保留预算预约，其金额属于模拟账本。
- **固定上游**：τ²-Bench-Verified `864350a8971a8f8ee9e7b8472e2edc380a806b0c`；MCPMark `cd45b7f57923b9b3985467f5139927575f83141c`。
- **核心改动文件**：
  - `research/adapters/tau2_adapter.py`（L56–L80）固定 Airline Train 前 20 题为 Dev，只将选定的 Train 任务构造为官方 Task；（L92–L160）分流执行轨迹/孤立候选，归档正式结果和失败归类；（L164–L197）通过官方 `run_task` 和 `EvaluationType.ALL` 执行，已完成任务断点跳过；（L200 起）CLI。
  - `research/adapters/pilot_budget.py`（L19–L78）以微人民币为单位，用峰值未命中价格和服务端最大上下文预先预约请求；（L84–L109）覆盖同步、异步调用，失败或中断保留最坏预约金额；（L60–L63）Tools JSON 递归排序。
  - `research/adapters/mcpmark_adapter.py`（L23 起）Standard Filesystem 30 题中固定排序前 20 题作为本地 Dev，剩余 10 题留作本地 Held-out；（L35 起）SDK 消息分流；（L91 起）容器内官方 Evaluator、仅选定任务的元数据与评测、异步预算、逐题完成标记。
  - `research/adapters/mcpmark.Dockerfile`：官方镜像导入失败后的 Filesystem 专用恢复镜像（构建验证中）。
  - `tests/test_tau2_pilot.py`：9 项新增单元测试，覆盖同步/异步预算、未知用量、续跑、Dev 固定划分与两种轨迹格式；全量单元测试 **79/79** 通过（原冻结基线 70/70）。沙箱内 Windows 临时目录权限导致原有 3 项测试失败，普通用户权限复验全部通过。

- **源码复用确认**：
  - `src/llm_client.py:L19–L33`：`LLMClient(model="deepseek-flash", timeout=60.0)`、`chat(messages, max_tokens=256, *, json_mode=False, tools=None, tool_choice=None)`；后续独立验证器可通过组合复用。
  - `src/structured_output.py:L89–L129`：`StructuredOutputPipeline(client)`、`attempt`、`repair`、`run`；现有 `validate_output` 直接绑定 `RetailIntent`，通用 `VerificationVerdict` 需在后续研究层适配，保留旧 Schema。
  - `src/tool_protocol.py:L14–L97`：模块级 `ToolCall`、`ToolResult` 与 `validate_tool_batch`、`build_assistant_tool_message`、`build_tool_message`、`build_tool_round`，支持工具调用结果对齐和 effect_state 记录。
  - `src/tool_context.py:L38–L80`：`ToolAwareContextManager(counter, strategy="full_history", config=None)`、`build(history, tools, *, max_output_tokens=None)`，完整工具轮次作为裁剪单位；`src/mock_retail.py:L35–L67` 的 `MockRetail.registry(*, include_mutating=True)` 供 Milestone 2 后续故障注入。
  - τ² 继续走官方 `run_task → Orchestrator → Evaluator`；MCPMark 走官方 Evaluator。研究层只在模型请求边界做预算和稳定 Tools 序列化，保留官方评分口径。

- **核心指标主表（实付与模拟严格区分）**：

  | Run ID / 实验组 | 完成 / 计划 | Pass^1 | Token / 请求 | 现金 RMB |
  | :--- | ---: | ---: | :--- | ---: |
  | `m1_airline_dry_smoke` | 0 / 3 | — | 0 次 | 0.00 |
  | `m1_airline_mock_smoke`（模拟提供方） | 3 / 3 | 2/3（仅链路测试） | 1200 输入 + 240 输出 / 12 次模拟；续跑新增 0 次 | 0.00 |
  | `m1_airline_provider_probe`（HTTP 拦截） | — | — | 2 次模拟 HTTP；500 响应未重试，第三次请求被熔断 | 0.00 |
  | `m1_airline_pilot`（真实 Vanilla 待 GO） | 0 / 10 | 待测 | 0 次 | 0.00 |
  | `m1_mcpmark_dry_pilot`（真实 Vanilla 待 GO） | 0 / 10 | 待测 | 0 次 | 0.00 |

  Airline 划分 Train 30 / Test 20，Dev 前 20 题，10 题 Pilot 为 `0,1,3,4,5,7,9,10,11,12`；官方 Test 仅用其 ID 检查集合互斥。τ² 原始 `tasks.json` 是 Train/Test 合并文件，研究层仅向官方 Task 构造器和 Evaluator 传入已冻结的 Train 白名单。MCPMark 没有官方 Train/Test 划分，采用固定任务目录清单形成独立本地划分。

- **红线预审**：
  - [x] `executed.jsonl` / `candidate_trace.jsonl` 独立文件；模拟 3 题候选泄漏 0，额外单测验证未得到环境结果的候选调用从执行轨迹中剥离。
  - [x] 固定 Dev 和 Held-out 互斥；两套 10 题 Pilot `task_ids.json` 已归档。MCPMark 以只读单任务发现替换避免官方全量元数据扫描。
  - [x] `--max-cost-rmb 3`、`--dry-run`、`--run-id` 续跑；`--max-new-tasks 3` 可在同一 10 题 `run_id` 和累计预算内先做在线微冒烟，再续跑剩余任务。Tools JSON `sort_keys=True`；峰值价格保守估算输入 ¥2/百万、输出 ¥8/百万，不抵扣缓存优惠。每次请求按最大 1,048,576 输入与 4,096 输出令牌预约约 ¥2.12992，使用量确定后结算，未知请求保留全额。保守预约可能提前熔断，优先保障现金上限。价格依据 [DeepSeek 官方人民币价目表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)（2026-12-19）。HTTP 探针验证 Airline 14 个工具的实际请求顶层键排序、无自动重试和付费请求前预算熔断。MCPMark 容器真实调用边界仍待环境验证。

- **Top 3 Bad Cases**（真实 Pilot 暂无；以下仅用于离线链路验证，不计研究性能）：
  1. `task_id=3`，`turn_idx=3`：模拟 `get_user_details` 请求不存在的 ID 出现工具错误；官方 `COMMUNICATE` 检查未通过。
  2. `task_id=0`，`turn_idx=3`：模拟查询不存在实体；官方 reward 为 1，记录为工具诊断事件。
  3. `task_id=1`，`turn_idx=3`：同样的模拟工具错误；官方 reward 为 1。值得检查任务奖励分项与过程错误是否一致。

- **待完成事项 / 卡点**：真实 DeepSeek 3–5 题在线冒烟和 10 题 Airline Pilot；真实 10 题 MCPMark Pilot；基线是否落在 45%–75% 及实际失败轨迹归类。当前进程、用户及机器环境均无 `DEEPSEEK_API_KEY`；需要用户配置凭据并回复 `GO`。WSL2 和 Docker 已启动，官方 MCPMark 镜像第三次下载后发现 78 个零字节包元数据（含 dotenv），正在尝试 Filesystem 专用恢复容器。未满足 4 小时止损条件，暂不切换 CRM-Agent-Bench。未启动大批量 API，未推进 Milestone 2。

### [Milestone 1 · Step 1–2 补充] 2026-12-19 20:23 / `m1_mcpmark_pilot`、`m1_mcpmark_mock_smoke`、`m1_mcpmark_provider_probe_v2`、`m1_airline_mock_partial` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **环境恢复结果**：构建并验证本地镜像 `reliable-agent/mcpmark-filesystem:m1`，镜像清单摘要为 `sha256:71c949c4fa824f4fbfd58e7dfe30c50cf08832897d8256dd6d27aace284b2339`。复用上游官方源码的只读挂载，专用 Dockerfile 内固定 Python 基础镜像摘要、Node 20.19.2（官方 SHA-256 校验通过）、MCP 1.12.1、LiteLLM 1.80.0、Pydantic 2.11.7、OpenAI SDK 2.2.0 与官方 Filesystem MCP Server 2025.12.18。依赖检查无冲突，禁网容器可导入官方 Evaluator 并执行真实本地文件工具。
- **实际耗时与成本**：自约 19:50 起至 20:23 的本轮本地准备约 33 分钟；MCPMark 3 个合成冒烟任务两阶段运行共约 4.10 秒（不含容器启动）；实付仍为 **¥0.00**。
- **恢复中的负结果**：① 官方镜像两次拉取 EOF，第三次下载成功但存在零字节包文件；② 首轮专用容器构建在 Debian npm 依赖解包时中断，改为校验过的官方 Node 二进制包完成构建；③ 兼容性检查发现 MCP 1.12.1 与 Pydantic 2.14 不兼容，按上游锁定 Pydantic 2.11.7 与 HTTPX 0.28.1 修复；④ `m1_mcpmark_provider_probe` 首次 HTTP 探针旧版 LiteLLM 拒绝 `thinking` 参数，研究层加入 `allowed_openai_params=["thinking"]` 后 `m1_mcpmark_provider_probe_v2` 成功；⑤ 首次合成任务因上游默认备份目录在只读挂载中而失败，将该运行时根定向到容器 `/tmp/mcpmark_runtime` 后复验成功。原始尝试文件保留，官方源码无修改。
- **补充核心指标**：

  | Run ID / 实验组 | 完成 / 计划 | 请求数 | Pass^1 | 现金 RMB |
  | :--- | ---: | ---: | ---: | ---: |
  | `m1_mcpmark_pilot`（恢复镜像，真实 Vanilla 待运行） | 0 / 10 | 0 | 待测 | 0.00 |
  | `m1_mcpmark_provider_probe_v2`（禁网 HTTP 拦截） | — | 2 模拟；第三次熔断 | — | 0.00 |
  | `m1_mcpmark_mock_smoke`（合成目录与模拟模型） | 3 / 3 | 6 模拟；先 1 后续 2 | 0/3（仅合成链路测试） | 0.00 |
  | `m1_airline_mock_partial`（模拟模型） | 3 / 3 | 3 模拟；先 1 后续 2 | 仅链路测试 | 0.00 |

  `m1_mcpmark_mock_smoke` 三题官方 Agent 调用实际 Filesystem `list_allowed_directories`，官方验证器、备份清理、原始轨迹、预算账本、分流归档及部分运行续跑均走通。合成目录刻意只提供 `smoke.txt`，三个任务（`desktop/music_report`、`desktop/project_management`、`desktop/timeline_extraction`）因预期业务文件不存在而未通过验证，这些结果不参与模型性能与饱和度统计。真实官方数据的分类下载在真实 Pilot 任务启动时进行。
- **最终离线红线**：两种轨迹格式独立文件，合成任务候选泄漏 0；固定 Dev/本地 Held-out 隔离；两个 HTTP 拦截探针均验证 2 次模拟请求、500 无重试以及第三次请求前硬预算熔断；Tools 键排序检查通过。最终两个 Pilot 的累计硬预算分别设为 ¥3，真实微冒烟使用 `--max-new-tasks 3` 在同一个 `run_id` 内执行，后续续跑不重复花费。MCPMark 的 ¥3 上限是本轮保守初始设置。
- **当前阻塞及协议位置**：尚无真实 API 凭据，尚未执行真实在线微冒烟，因此尚未进入 GO 后大批量阶段及 Step 3 源码带学。需本机配置 `DEEPSEEK_API_KEY`（无需在聊天中提供密钥），先完成真实微冒烟再等待 `GO` 进行余下 Pilot。真实 Pass^1、10 条实际失败轨迹和饱和度验收均尚未取得；保持当前阶段 Milestone 1。
- **收尾检查**：最终 79 项单元测试再次通过；Git 标签和 HEAD 仍为冻结提交，上游跟踪文件无差异。异步 HTTP 探针结果已写盘后发现 LiteLLM 后台线程使测试容器残留，已确认容器身份并停止；MCPMark 容器入口在官方结果和预算账本持久化后显式结束独立进程。当前无本轮后台实验、无付费请求运行。

### [Milestone 1 · 智川云开发渠道适配] 2026-12-19 21:15 / `m1_airline_gpuhome_pilot`、`m1_mcpmark_gpuhome_pilot` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **渠道决定**：开发阶段使用智川云 `deepseek-v4.1-flash-1214`（LiteLLM 路由 `openai/deepseek-v4.1-flash-1214`），正式实验切换官方 `deepseek-flash`。智川云 Base URL 为 `https://tokens.gpuhome.cc/v1`，凭据仅从 `GPUHOME_API_KEY` 进程环境读取；未将密钥写入运行配置或预算文件。官方渠道仍由 `--provider deepseek` 显式选择，原默认及原有官方 run_id 配置保留。
- **核心改动**：`research/adapters/provider_config.py:L7–L46` 固定两个提供商的模型、地址、凭据和价格档案，校验恢复配置；`research/adapters/pilot_budget.py:L19–L85` 按档案约束模型、地址、凭据、输出上限、重试和排序，在智川云路由用 `extra_body` 透传思考参数；`research/adapters/tau2_adapter.py:L165–L251`、`research/adapters/mcpmark_adapter.py:L92–L227` 共用提供商档案，在各自运行目录单独冻结配置，MCPMark 容器仅显式传递所选凭据变量；`tests/test_tau2_pilot.py` 增加四项路由、凭据隔离和恢复配置回归测试。
- **价格及硬预算**：智川云模型广场当时显示 3.3 折，输入 ¥0.33/百万、输出 ¥1.32/百万及缓存读取 ¥0.0066/百万。该平台存在分组及动态计费，因此开发阶段仍按官方峰值输入 ¥2/百万、输出 ¥8/百万作为保守预算计价上限，不按展示的瞬时折扣放松熔断；用户应核实实际分组、关闭跨分组重试，并为两个 ¥3 Pilot 设置合计 ¥6 的服务端 Key 额度（若平台支持人民币额度）。价格依据 [智川云模型广场](https://tokens.gpuhome.cc/pricing) 及 [分组计费文档](https://docs.gpuhome.cc/docs/model-api/key-groups-and-billing.html)。实际费用以平台账单为准。
- **离线红线验证**：两个新 Pilot 均 `--provider gpuhome --dry-run` 通过，原有官方 Pilot dry-run 仍可无差异读取。同步与异步 HTTP 探针分别验证 14 个工具、正确 `POST /v1/chat/completions`、独立智川云占位密钥、准确的模型 ID、`thinking=disabled` 请求 JSON、零客户端重试与预算熔断；每个探针模拟 2 次 HTTP 请求，第三次请求在客户端被拦截。MCPMark 旧版 LiteLLM 首次异步探针因 OpenAI SDK 不接受顶层 `thinking` 参数失败，改为 `extra_body` 后两版本重测通过。全部 83 项单元测试通过。
- **本轮耗时与成本**：适配与复验约 7 分钟，实际现金成本 ¥0.00。冻结的 `src/` 和两个上游 Benchmark 跟踪文件均无差异。最终检查尚未发现 `GPUHOME_API_KEY` 的进程、用户或机器级环境变量。
- **本轮指标**（真实收费 API 0，现金支出 ¥0.00，正式模型 Pass^1 待测）：

  | Run ID | 验证内容 | 请求数 | 实付 RMB |
  | :--- | :--- | ---: | ---: |
  | `m1_airline_gpuhome_pilot` | 固定 Train 10 题 dry-run | 0 | 0.00 |
  | `m1_mcpmark_gpuhome_pilot` | 本地 Dev 10 题 dry-run | 0 | 0.00 |
  | `m1_gpuhome_airline_http_probe_v2` | 模拟 HTTP 200/500 与熔断 | 2 模拟 | 0.00 |
  | `m1_gpuhome_mcpmark_http_probe_v2` | 模拟异步 HTTP 200/500 与熔断 | 2 模拟 | 0.00 |
  | `m1_gpuhome_airline_mock_smoke` | 3 题模拟供应商，先 1 后续 2，断点续跑通过 | 3 模拟 | 0.00 |
  | `m1_gpuhome_mcpmark_mock_smoke` | 3 题合成 Filesystem 任务，先 1 后续 2，官方 Agent、工具、评测与归档通过 | 6 模拟 | 0.00 |

  配置、请求和归档链路已验证。合成 Filesystem 三题因缺少预期业务文件而未达到官方任务评分，仅用于链路验收。真实模型表现必须通过在线真实任务重新测定。智川云 HTTP 用量进入本地独立预算账本；官方 τ² 的 LiteLLM 成本映射对该第三方模型标识可能返回 0，现金估算以 PilotBudget 和平台实付日志为依据。

- **当前待办**：用户配置智川云 Key 后，在同一冻结的 10 题 run_id 内先执行 3 题真实微冒烟；核对平台模型、工具调用、Token 及账单（包括分组、动态价格与思考参数），再完成红线核查并等待 `GO` 续跑。两个渠道的结果分别归档；目前未取得真实失败轨迹与饱和度结果。

### [Milestone 1 · 在线前置校验] 2026-12-19 21:23 / `m1_airline_gpuhome_pilot`、`m1_mcpmark_gpuhome_pilot` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- 用户已配置 `GPUHOME_API_KEY` 与 `DEEPSEEK_API_KEY`，均在 Windows 用户级环境变量中存在。运行时仅加载需要的渠道 Key，不输出其值。
- 首次模型列表检查使用 Python urllib，因证书链过期被 TLS 校验拒绝；随后使用实际 SDK 的 HTTPX，无密钥请求通过 HTTPS 校验并返回 HTTP 401。使用合法智川云 Key 的 `GET /v1/models` 成功返回模型列表。未关闭 TLS 验证。
- **前置阻塞**：当前智川云 Key 只开放 `deepseek-v4-1-flash-261214`，冻结开发配置指定的 `deepseek-v4.1-flash-1214` 不在该 Key 的可用列表中。该平台将这两项作为独立模型 ID 展示，因此待用户确定更改密钥模型权限或采用另一模型 ID。尚未改变任何模型配置或启动付费请求。
- **指标及成本**：校验耗时约 1–2 分钟，两个真实 Pilot 均为 0/10、Pass^1 待测、真实推理请求 0、累计实际支出 ¥0.00。无真实 bad case；上述问题归类为鉴权后的模型可用性/环境前置校验。3 题真实微冒烟仍待模型权限确认，大批量 GO 及 Step 3 尚未触发。

### [Milestone 1 · 智川云固定分组及首次在线请求] 2026-12-19 21:30 / `m1_airline_gpuhome_pilot` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- 用户选择保留 `deepseek-v4.1-flash-1214`。已将唯一开发 Key 的固定分组保存为 `tencent-deepseek-v4.1-flash-1214`（0.33x），原 Key 值及本地配置保持有效；API 模型列表再次核验已确认可用的精确模型 ID。
- **真实请求负结果**：Airline 首题（`task_id=0`，首次 LLM 请求，尚未形成官方轨迹）收到 `PermissionDeniedError: Insufficient user quota, remaining quota: ¥0.000000`，平台拒绝推理，无可结算 Token。原始失败保留在 `experiments/v2/m1_airline_gpuhome_pilot/online_smoke.log`，run 状态 `interrupted`；请求 ID `202612191329448543800228268d9d6hFtHUsp7` 可用于核对平台账单。
- **预算**：1 次被拒请求、完成 0/10、Pass^1 待测、输入输出可结算 Token 0。因缺少响应 usage，硬预算账本按设计保留 ¥2.12992 的未知请求最坏预约，尚无证据表明发生真实扣费；该值是保守预约而非实付金额。原 run_id 和账本保留，待核对零扣费后才可在独立新 run_id 内重启真实微冒烟，避免重复占用或虚假结算原预算。MCPMark 尚未发起真实请求。
- **当前阻塞**：智川云大模型 API 钱包可用额度为零，已提醒用户划入可用余额。需待余额到位及账单核对，再进行 3 题真实在线冒烟。未启动任何大批量实验，Step 3 与后续 Milestone 仍未开启。
- **费用复核**：在线拒绝后检查智川云密钥管理页，固定 1214 分组已生效，唯一开发 Key 显示「已用 0」。因此本次被拒请求无平台消费记录，实际累计支出仍为 ¥0.00；原预算账本的未知预约 ¥2.12992 不抹除。余额到位后使用独立新 run_id 恢复微冒烟。

### [Milestone 1 · GPuHome Airline 真实微冒烟] 2026-12-19 21:51 / `m1_airline_gpuhome_pilot_funded` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- 用户确认到账，使用新 run_id，保留上一失败档案。固定腾讯 1214 分组、`--provider gpuhome --max-cost-rmb 3 --max-new-tasks 3`，未启动剩余任务。
- **实际耗时** 102.34 秒，40 次模型请求均有 usage、无未结算请求；142,744 输入及 2,564 输出 Token。按本地保守上限计价 **¥0.306**；按之前观察到的空闲时段输入 0.33/百万、输出 1.32/百万且全量缓存未命中估算约 **¥0.05049**，实际账单待平台复核。供应商返回的 LiteLLM 旧映射成本缺失，不能将官方轨迹中 cost=0 当成免费。
- **真实指标**：

  | task_id | 官方 reward | 终止原因 |
  | :--- | ---: | :--- |
  | 0 | 1.0 | user_stop |
  | 1 | 1.0 | user_stop |
  | 3 | 1.0 | user_stop |
  | 合计 | 3/3 | Pass^1=100%（仅三题样本） |

  `candidate_trace.jsonl` 记录数 0，执行轨迹 3 条。微冒烟无官方失败 Bad Case；样本仅三题，尚不能据此决定是否饱和。继续等待完整 10 题 Pilot 结果。
- 已开始 MCPMark 真实 3 题微冒烟；仍未启动任一实验的剩余 7 题，等待完整微冒烟与 GO 红线确认。

### [Milestone 1 · GPuHome MCPMark 真实微冒烟与红线快检] 2026-12-19 21:54 / `m1_mcpmark_gpuhome_pilot` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **实际耗时及请求**：99.38 秒，25 次付费推理请求均取得 usage；429,751 输入 Token、8,654 输出 Token，无未知请求。固定目录、官方真实初始文件、官方 Agent、真实 MCP 文件操作和官方评测均正常运行。第三题 `desktop/timeline_extraction` 在首次模型请求前被预算门拒绝，未计入任务完成数及 Pass^1。
- **核心真实微冒烟指标**：

  | 实验组 | 已完成 / 目标 | Pass^1 | 模型请求 | 输入 / 输出 Token | 现金保守上限 | 按观测空闲时段单价且全部缓存未命中的估算 |
  | :--- | :---: | :---: | ---: | :--- | ---: | ---: |
  | GPuHome Airline Vanilla | 3/10 | 3/3 = 100% | 40 | 142,744 / 2,564 | ¥0.306000 | ¥0.050490 |
  | GPuHome MCPMark Vanilla | 2/10 | 1/2 = 50% | 25 | 429,751 / 8,654 | ¥0.928734 | ¥0.153241 |
  | 已完成真实微冒烟合计 | 5/20 | — | 65 | 572,495 / 11,218 | ¥1.234734 | ¥0.203731 |

  平台侧钱包页面的首次读取显示旧缓存，后续刷新读取超时，未取得可靠实付数；因此上表现金成本采用 token 估算与硬预算保守上限，不将界面旧数据或官方 LiteLLM 未映射的零成本作为实际扣费。缓存命中/未命中字段在当前 SDK 响应对象中未被保留，暂不能计算实际折扣及缓存命中率。累计现金支出待账单复核，之前被拒请求已核对零扣费。
- **Top Bad Case / 过程卡点**：
  1. `desktop/project_management`，执行轨迹索引 98–101 的 `move_file` 将 `exp_record.md`、`experiment_summary.md`、`README.md` 与 `analysis_report.md` 按原文件目录归入实验项目或数据分析目录，但官方目标要求放入 `learning/resources`。初步归因：分类规则理解/作用域错误。官方校验报告 ML 项目 9/6、数据分析 8/7、学习资源 3/7。
  2. `desktop/timeline_extraction`，第 1 个模型请求前预算熔断，未评分。保守累计 ¥0.928734 + 下一次最坏预约 ¥2.12992 = ¥3.058654，高于该 run 的 ¥3 硬上限。属于预算/基础设施终止，不能计作模型正确率失败。
  3. Airline 任务 0、1、3 均官方通过，本轮无其他真实评分失败。
- **红线快检**：
  - [x] 两个 `run_id` 的执行 JSONL 和候选 JSONL 分离，已完成 5 题候选泄漏记录数均为 0。
  - [x] Airline Dev 20/官方 Train 30 与 Test 20 隔离；MCPMark 本地 Dev 20 与 Held-out 10 隔离，微冒烟任务均位于各自固定 Dev/Pilot 白名单。
  - [x] 两个 Pilot 都设定独立 `--max-cost-rmb 3`，Tools JSON `sort_keys=True` 经此前 HTTP 探针验证，MCPMark 本轮在新请求发出前实际触发硬熔断。
- **待 GO 的事项**：Airline 可按原配置继续剩余 7 题；MCPMark 当前保守计价账本已无法覆盖新请求。需在用户确认后，核实固定 1214 分组动态计费最高档并采用可证明的保守网关费率，或经用户明确授权调整硬预算，再续跑剩余 8 题；保留已完成结果及原计价档案，不在同一 run_id 静默改变已冻结配置。完整 10 题饱和度验收、真实失败轨迹数量和 Step 3 后台带学尚未完成。

### [Milestone 1 · GPuHome Airline Pilot 续跑与预算熔断] 2026-12-19 17:17 UTC / `m1_airline_gpuhome_pilot_funded` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **运行结果**：用户回复 `GO` 后按原冻结配置续跑，`--max-cost-rmb 3`。此次续跑约 150.85 秒，累计本 run 约 253.20 秒；共 98 次请求、397,452 输入及 9,452 输出 Token。保守官方峰值记账上界 ¥0.870520；按智川云页面观测的固定分组单价（¥0.33/百万输入、¥1.32/百万输出，假设全未缓存）估算约 ¥0.143636。平台实付尚未由账单复核，LiteLLM 未映射模型的 cost=0 不作费用证据。
- **指标**：Airline 固定 Dev 清单完成 6/10，官方 reward 5/6，当前 Pass^1=83.33%；task_id `0,1,3,4,5` 通过，task_id `7` 未通过。剩余 task_id `9,10,11,12` 未完成。执行轨迹 6 条，候选轨迹 0 条，未结算请求 0。Run 状态 `budget_stopped`：累计 ¥0.870520 + 下一次最坏预约 ¥2.129920 = ¥3.000440，超过硬上限 ¥3.000000，故 task_id `9` 在首次模型请求前熔断。没有放宽预算或改变冻结价格档案。
- **M1 当前指标**：Airline 6/10（5/6 通过）；MCPMark 2/10（1/2 通过）；二者仍是各自固定 Dev 清单的部分结果，不能合并作为主战场 Pass^1。Airline 部分 Pass^1 已高于 RUNBOOK 的 75% 饱和观察线，但 10 题基线尚未完成，暂不据此切换基准或进入后续 Milestone。
- **Top 3 失败/卡点**：
  1. Airline `task_id=7`：官方 reward 0，终止原因 `user_stop`，`COMMUNICATE`、`DB` 分项失败；需查看官方轨迹中对用户意图确认和数据库操作的处理。
  2. MCPMark `desktop/project_management`：执行索引 98–101 将四个文档移入错误目录；初步归因是分类规则/目标目录作用域混淆。
  3. MCPMark `desktop/timeline_extraction`：首次模型请求前被 ¥3 硬预算熔断，未评分；这是预算边界事件，不计作模型失败。
- **改动文件与源码锚点**：本轮只追加此进度记录，未改研究实现；运行路径为 `experiments/v2/m1_airline_gpuhome_pilot_funded/`。实现锚点：`research/adapters/pilot_budget.py:54` 预留并在请求前熔断，`:85` 按真实 usage 结算；`research/adapters/tau2_adapter.py:93` 分离执行与候选工具调用，`:131` 写轨迹与 summary，`:165` 按冻结 manifest 续跑。
- **待办/卡点**：核实 GPuHome 固定分组计费上限和实际账单；在不变更已归档 run 配置的前提下决定如何完成剩余 Airline/MCPMark Pilot；再依据完整 10 题 Pass^1 执行 RUNBOOK 的饱和度分支。Milestone 1 未完成，未启动后续 Milestone。

### [Milestone 1 · GPuHome 新费率续跑完成] 2026-12-19 17:50 UTC / `m1_airline_gpuhome_continuation_v033`, `m1_mcpmark_gpuhome_continuation_v033` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **续跑档案与价格迁移**：旧 run 配置及原预算文件未改写。各自新 run_id 保存父账本副本 `budget_parent_official_peak.json`，只继承已完成任务；settled 请求按存档 prompt/completion token 用新 GPuHome 档位重算，并记录 `lineage.json`。两 run 的任务白名单与父 run 相同，未重复执行已完成题。单次完整最坏预约 ¥0.351437，估算按微元向上取整；费率是固定腾讯 0.33x 组当前展示值，仍是预算估算，非平台账单保证。
- **Airline 结果**：`m1_airline_gpuhome_continuation_v033` 完成 10/10，9/10 通过，Pass^1=90%；161 次请求，668,259 输入、15,866 输出 Token，保守上界 ¥0.241543，154.22 秒，未结算 0，候选调用 0。唯一失败为 task_id `7`，reward 0，`COMMUNICATE+DB`，termination `user_stop`。
- **MCPMark 结果**：`m1_mcpmark_gpuhome_continuation_v033` 完成 10/10，3/10 通过，Pass^1=30%；290 次请求，7,243,135 输入、51,973 输出 Token，保守上界 ¥2.458980，672.09 秒，未结算 0，候选调用 0。失败 task 为 `desktop/project_management`、`desktop/timeline_extraction`、`desktop_template/budget_computation`、`desktop_template/contact_information`、`desktop_template/file_arrangement`、`file_context/file_splitting`、`file_context/pattern_matching`；后两题均因模型达到 100 回合上限终止。
- **M1 主表（真实 GPuHome，官方峰值前缀 run 与新费率续跑合并展示；实付须平台日志核账）**：

  | Benchmark | 已完成/目标 | 通过/完成 | Pass^1 | 总请求 | 保守估算上界 | 新续跑耗时 |
  | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
  | Airline Vanilla | 10/10 | 9/10 | 90% | 161 | ¥0.241543 | 154.22 秒 |
  | MCPMark Filesystem Vanilla | 10/10 | 3/10 | 30% | 290 | ¥2.458980 | 672.09 秒 |

- **Top Bad Cases**：① Airline task 7：沟通及数据库检查失败，需查看确认用户意图与执行查询顺序；② MCPMark `file_context/file_splitting`：Max turns 100 exceeded，模型不断重读同一大文本，无法完成拆分；③ MCPMark `file_context/pattern_matching`：Max turns 100 exceeded，重复读取同一文件并重复规划。另有五个任务官方 verifier 未通过。
- **代码与验证**：GPuHome 预算费率配置在 `research/adapters/provider_config.py`；Decimal 估算和向上取整在 `research/adapters/pilot_budget.py`；续跑回归在 `tests/test_tau2_pilot.py`。该测试文件 13 项通过。分流归档位于 `research/adapters/tau2_adapter.py:93–154` 与 `research/adapters/mcpmark_adapter.py:40–89`。本轮没有改 `src/` 或固定第三方 benchmark。
- **RUNBOOK 决策/卡点**：Airline Pass^1=90%，超过 75% 饱和线，按 RUNBOOK 应切换 CRM-Agent-Bench；MCPMark Pass^1=30%，仍在 45%–75% 目标区间以下且有两例 100 回合循环。需要确认 CRM-Agent-Bench 的可用适配器和 Dev/Held-out 划分；当前未启动后续 Milestone，也未读取 held-out。
- **红线回顾**：执行轨迹与候选轨迹分别归档，两个续跑候选调用均 0；Dev 与 Held-out 清单沿用父 run；两 run 的硬上限均 ¥3，均未触发熔断。平台实际账单未从 usage log 核实，展示价折扣与缓存字段不等同于最终实付。

### [Milestone 1 · CRM-Agent-Bench 切换与 API 冒烟] 2026-12-19 19:03 UTC / `m1_crm_customer_support_gpuhome_smoke_v3`, `m1_crm_customer_support_gpuhome_smoke_v4` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **上游冻结**：官方 Salesforce 仓库 `salesforce-misc/crm-agent-bench` 检出到 `08d474628c2e4bd287b84bd7fb49f8d8e4ec316f`，benchmark v2.7.0 / dataset v1.5.0。上游包含 555 题、9 个业务域；本地 Git working tree clean。上游 `benchmark_spec` 的 freeze-lock 检查报告 lockfile stale（未重写上游 lock）；官方 `--gold` 验证 555/555 通过。
- **适配实现**：新增 `research/adapters/crm_adapter.py`，将 Agent、模拟用户、语义评审都路由至固定 GPuHome 模型，并统一包进 `PilotBudget` 请求前预留/usage 结算；禁用额外 reasoning_effort 和重试；上游任务逐题落盘，可跳过已有完成题。Dev 固定为 customer_support 前 N 个 canonical task ID，来源文件 SHA256 写入 manifest；本次 smoke N=3，正式 M1 清单 N=10，剩余全体任务记为 held-out。执行与候选轨迹文件物理分开。
- **适配测试**：新增 `tests/test_crm_adapter.py`，更新 `tests/test_tau2_pilot.py` 验证小于输出上限的有界请求；合并运行 15 项测试通过。
- **微冒烟 A**：`m1_crm_customer_support_gpuhome_smoke_v3`，3/3 完成；两项可评分结果 0/2 通过，另 1 项被官方语义评审标记 `grader_infrastructure` 并排除分母，Pass^1=0%。109 次请求，313,745 输入 / 13,092 输出 Token，保守本地费用 ¥0.120875，日志时间差约 278.23 秒，无未结算请求。观察到 Agent 对退款未完成预期工具动作；语义 judge 的 contradiction evidence 不满足上游严格引用格式。初次少量结果作为负结果保留。
- **微冒烟 B（reasoning_effort 关闭后）**：`m1_crm_customer_support_gpuhome_smoke_v4`，3/3 完成、2 项有效评分中 1 项通过、1 项 verifier 失败，Pass^1=50%；1 项 judge 基础设施错误排除。34 次请求，47,873 输入 / 3,315 输出 Token，费用估算上界 ¥0.020188，79.26 秒，无未结算请求。task `billing_payment_check_01` 通过；`billing_refund_01` 未完成调用；`general_account_info_01` 因 judge 违反“证据必须是 assistant 原文引用”规则被排除。
- **累计 CRM smoke 估算**：143 次请求，361,618 输入 / 16,407 输出 Token；本地预算估算 ¥0.141063。智川云实际扣费未从 usage log 核对；用户此前截图显示余额 ¥5.92，但这不等价于本两次 smoke 的账单明细。
- **核心文件/行号**：`research/adapters/crm_adapter.py:27` 选取并哈希冻结 Dev；`:56–83` 统一配置三种角色与预算入口；`:93–123` 逐题可续跑归档并对 infrastructure error 排除 Pass^1 分母；`research/adapters/pilot_budget.py:32` 向上取整费用、`:55` 校验请求约束；`tests/test_crm_adapter.py:7` 检查 Dev/Held-out 互斥。
- **下一步与门槛**：微冒烟有效样本太小（2 题），仅用于连通性与边界检查，不作为 baseline。准备 customer_support 固定 10 题 Dev Pilot（`--max-cost-rmb 3`），启动前需输出三项红线并等待用户 `GO`。此前 Airline 10 题 Pass^1=90% 仍触发 RUNBOOK 的 CRM 分支；MCPMark 10 题 Pass^1=30%，其两个 100 回合错误保留。Milestone 1 未完成，未进入 Milestone 2。


### [Milestone 1 · CRM Pilot 执行前冻结] 2026-12-19 19:04 UTC / `m1_crm_customer_support_gpuhome_pilot_v1` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- CRM 适配的 split 更新为固定 20 题 Dev 校准集；其中前 10 题组成 M1 Pilot，另外 535/555 canonical tasks 保持 Held-out（包括 customer_support 内剩余 105 题）。dry-run 通过，配置写入 `experiments/v2/m1_crm_customer_support_gpuhome_pilot_v1/`，没有付费请求。
- 最近回归 15 项通过；3 题 API 冒烟（max_turns=5）完成 34 次请求、1/2 个有效评分通过、1 个语义 judge infrastructure 结果排除，费用估算 ¥0.020188，约 79.26 秒。另一次 109 请求的 3 题试跑作为负结果保留，费用估算 ¥0.120875。
- 执行/候选 JSONL 分流、20/535 Dev/Held-out 隔离、¥3 预算、请求内 Tools 键排序核查通过。完整 10 题付费 Pilot 尚未启动，等待用户 GO。

### [Milestone 1 · CRM-Agent-Bench 10 题 Pilot 完成] 2026-12-19 19:20 UTC / `m1_crm_customer_support_gpuhome_pilot_v1` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **结果**：10/10 题完成；9 个有效评分中 4 通过，Pass^1=44.44%。1 题 `general_account_info_01` 因上游 semantic judge 的证据格式校验错误标为 `grader_infrastructure`，从官方有效评分分母排除。300 次模型请求（Agent、模拟用户、语义评审共用预算），775,628 输入 / 35,998 输出 Token，预算估算上界 ¥0.303615，session 728.88 秒；未结算请求 0，候选调用 0。平台实际扣费尚未从 usage log 独立核对。
- **Top 3 Bad Cases**：① `billing_refund_01`，16 turns：未调用 `get_invoice`/`process_refund`，退款状态仍为 Paid；初步归因是无法从提供的账号/订单信息完成任务动作。② `billing_payment_check_01`，16 turns：未调用 `check_payment`/`check_account_balance`，回复无法确认支付及余额；工具策略/目标分解失败。③ `support_triage_lookup_priya_01`，16 turns：调用 customer lookup 但参数把 `CUST-1003` 写成 `CUST1003`，且未报告 Premium tier；初步归因是精确参数遵循和状态证据提取失效。`general_account_info_01` 的 semantic judge 结构/证据引用错误属于基础设施，不记模型失败。
- **分流/隔离检查**：`executed.jsonl` 10 行、`candidate_trace.jsonl` 0 行，物理文件分开；本 run 的 10 题均包含于 20 题 Dev 清单，Held-out 535 题未执行；¥3 硬预算无熔断，Tools 键排序由 `PilotBudget` 执行。
- **RUNBOOK 结论**：Airline 90% 已触发 CRM 分支；CRM 首轮 44.44% 比 45% 下限低 0.56 个百分点，尚未满足 45%–75% 饱和验收。建议在不读 Held-out 的前提下，以新 run_id 续跑 Dev 清单剩余 10 题，扩大到 20 题再判断；需要新的 GO 后启动。Milestone 1 尚未通过验收，未进入 Milestone 2。


### [Milestone 1 · CRM-Agent-Bench 20 题 Dev 校准验收] 2026-12-19 19:21 UTC / `m1_crm_customer_support_gpuhome_pilot_v1` + `m1_crm_customer_support_gpuhome_dev20_continuation` / `d3e81e3e906fddfe3c88b7a4c3d90ea488800625`

- **最终主指标**：20 题 Dev 全部完成；官方严格评分有效 18 题，9 通过、9 失败，Pass^1=50.00%；2 题因 semantic judge `grader_infrastructure` 排除。累计 420 次请求，940,528 输入 / 45,225 输出 Token，合并保守费用上界 ¥0.370267（包含首轮已结算账本），续跑实际耗时 233.71 秒，总会话约 962.59 秒。累计账本全 settled、未结算 0。
- **轨迹与拆分**：新续跑 run_id 从父 run 继承 10 条结果/完整请求账本，仅新增执行 Dev task 11–20。`executed.jsonl` 20 行，`candidate_trace.jsonl` 0 行，未读或执行 Held-out 535 题；每次请求仍在 ¥3 系列预算内，工具 JSON 排序已启用。父 run 与子 run 配置和源账本分别保存。
- **Top 3 Bad Cases**：① `billing_refund_01`：缺少 `get_invoice`、`process_refund`，最终状态仍为 Paid，沟通回复也未确认退款；② `billing_payment_check_01`：未调用 `check_payment` 与 `check_account_balance`，且回复称无法核实；③ `support_triage_lookup_priya_01`：期望客户 ID `CUST-1003`，实际参数 `CUST1003`，并漏报 Premium tier。初步归因分别为拒绝/无法闭环业务工具动作、缺少账户查询计划、参数精确性和证据读取失误。
- **其余失败/排除项（严格评分）**：有效失败另有 `complex_confused_customer_01`（漏查 invoice）、`negative_escalation_01`（违反升级语义要求）、`support_triage_classify_billing_01`（未调用分类工具）、`support_triage_high_priority_escalate_01`（漏掉 fetch/classify 步骤）、`support_triage_kb_billing_01`（知识回复矛盾）、`support_triage_kb_sso_01`（遗漏 SAML/证书/IdP 关键事实）、`support_triage_lookup_priya_01`（已列在 Top 3）；`general_account_info_01` 与 `support_triage_kb_setup_01` 两题是 semantic judge 引用校验基础设施错误，不算模型失败。
- **验收结论**：CRM-Agent-Bench customer_support Pass^1=50%，落入 RUNBOOK 45%–75% 窗口，达到 Milestone 1 饱和度基线门槛。Airline 90% 及 MCPMark 30% 仍如实保留，未读 Held-out；M1 失败归因可交接。Milestone 1 可关闭，未进入 Milestone 2。

### [Milestone 2 · GatedAgent 本地实现与确定性验证] 2026-12-20 / `m2_gated_local_validation` / `fd3462ac99ad1a7f7ae48f6436e0053184ea65de`（实现未提交）

- **状态**：包装器、轨迹分流、C0 行为自检和 30 组故障注入已实现并通过本地回归；RUNBOOK 要求的 10 题付费 vanilla/C0 对照尚未运行，M2 尚未验收。
- **本次耗时与成本**：本地单测约 0.74 秒，故障注入矩阵约 0.08 秒；真实 API 请求 0，成本 ¥0.00。
- **核心改动**：`research/harness/gated_wrapper.py`（L1–L68）以 ToolExecutor guard 接入门控，异常 fail-closed，候选轨迹与实际 handler 执行轨迹分别写入独立文件；`tests/test_gated_splitter.py`（L1–L55）检查拒绝草稿隔离、Vanilla/C0 可观察等价和路径冲突；`tests/test_fault_injection_30.py`（L1–L54）注入 30 种 gate 拒绝/异常并确认 handler 零调用。
- **验证结果**：目标测试 4/4 通过；全量基线与新增测试 89/89 通过。离线 MockRetail 冒烟未访问网络或付费 API。Bad Case：无（当前均为合成确定性故障）。
- **红线（付费对照启动前）**：候选 JSONL 与执行轨迹物理分流已由测试确认；Dev/Held-out 隔离需在10题 run 配置核对，当前 wrapper 本身不读取数据集；`--max-cost-rmb` 与 Tools JSON `sort_keys=True` 须由 CRM 适配器继续承载并在启动前 dry-run 检查。待完成配置和三项红线检查后再请求 GO。
- **当前卡点**：完成 10 题 vanilla/C0 的同任务对照配置；Dev 前 20 题与 Held-out 535 题继续隔离。无模型评分，无 Top 3 Bad Case。

### [Milestone 2 · 10 题 Vanilla/C0 离线等价复核] 2026-12-20 / `m2_c0_offline_10` / `fd3462ac99ad1a7f7ae48f6436e0053184ea65de`（实现未提交）

- **结果**：10 个确定性 MockRetail 输入逐题由原始 AgentRuntime 与 GatedAgent C0 执行，终止原因、答案、历史、用量、计数器及去除 request_id/耗时后的轨迹全部相同，10/10 等价。C0 现在直接委托原 Runtime，不替换 guard。
- **本次耗时与成本**：目标测试约 0.16 秒；全量 89 项约 0.73 秒；真实 API 0 次，费用 ¥0.00。无 Top 3 Bad Case（纯本地合成样本）。
- **红线现状**：测试验证候选和 executed 文件路径不同且拒绝草稿不写入执行轨迹；付费 benchmark 的 Dev/Held-out task ID 清单仍需在其独立 run 配置中检查；CRM 适配器支持 `--max-cost-rmb` 与 `--dry-run`，Tools 参数排序实现已在 `pilot_budget.py`，但该适配器不驱动本地 GatedAgent，因此暂未声称付费对照已满足红线。
- **下一步**：若按 RUNBOOK 执行真实 10 题基准 vanilla/C0 对照，先增加适配器运行入口并 dry-run 核对 split、硬预算、排序与轨迹物理分流，再等待 GO。当前 M2 代码与离线验收完成，付费 benchmark 验收未完成；不进入 M3。

### [Milestone 2 · 混合批次轨迹隔离修正] 2026-12-20 / `m2_trace_split_mixed_batch` / `fd3462ac99ad1a7f7ae48f6436e0053184ea65de`（实现未提交）

- **发现与修复**：同一批次部分 ToolCall 被拒、部分调用 handler 时，执行轨迹原先可能保留整批请求字段。现改为仅输出 `handler_invoked=True` 对应的 tool_calls/tool_results，候选文件仍分别记录各门控决策。
- **验证**：新增混合批次回归（拒绝 ORD-202、执行 ORD-101），执行轨迹仅含 allow-me；新增目标测试 5/5，全量测试 90/90。耗时约 0.74 秒，API 请求 0，¥0.00。无模型 Bad Case。
- **待办**：付费 benchmark 对照入口及其三项红线配置仍未实现/验证；M2 尚未完全验收，不进入 M3。

### [Milestone 2 · Vanilla/C0 运行入口与付费前置核查] 2026-12-20 / `m2_c0_preflight` / `fd3462ac99ad1a7f7ae48f6436e0053184ea65de`（实现未提交）

- **入口**：新增 `research/harness/compare_c0.py`，固定 10 个 MockRetail Dev task，支持 vanilla/gated_off/both、GPUHome provider、dry-run、逐题结果检查点续跑。上下文估算上限 4096 Token，输出上限 128；每次请求按该上限与 GPUHome 显示单价预留约 ¥0.001521，理论最多 120 次请求的预约约 ¥0.18252，实际仍受 `--max-cost-rmb` 熔断约束。Tools JSON 排序复用 `PilotBudget`。
- **轨迹**：`candidate_trace.jsonl` 与 `executed_trajectory.jsonl` 是不同物理文件；C0/Vanilla 运行结束后从每题结果幂等重建 executed 文件，且只写实际调用 handler 的工具。Dev task 清单固定 10 项，Held-out 清单为空（本次是 MockRetail 本地固定集，不读取外部 held-out）。
- **Dry-run**：`python -m research.harness.compare_c0 --run-id m2_c0_preflight --max-cost-rmb 3 --mode both --dry-run` 成功，列出 10 个 Dev task、0 个 Held-out、独立轨迹文件、排序开启和预算。真实 API 请求 0，费用 ¥0.00。
- **验证**：全量测试 90/90；py_compile 通过。新增适配器仍未经过真实网络响应验证。M2 本地实现/干跑准备完成，实际对照待用户 GO；M3 未开始。
- **Bad Cases / 卡点**：本地样本无失败需归因；待 GO 后验证 GPUHome 接口的真实工具调用兼容性与真实 usage 结算。

### [Milestone 2 · GPuHome Vanilla/C0 10×2 对照完成] 2026-12-20 / `m2_c0_gpuhome_10x2_final` / `fd3462ac99ad1a7f7ae48f6436e0053184ea65de`（实现尚未提交）

- **主表**：| 模式 | Dev 题数 | 完成 | 终止 stop | API 请求 | 输入/输出 Token | 费用估算 |
  | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
  | Vanilla | 10 | 10 | 10 | 20 | 合并账本 29,080 / 1,800 | 合并账本 ¥0.011993 |
  | gated_off (C0) | 10 | 10 | 10 | 20 | 同上 | 同上 |
  Vanilla/C0 共用预算账本；40 次请求全部结算，未结算 0；单 run 耗时 69.41 秒。两模式工具调用序列 10/10 相同；自然语言答案逐字相同 0/10。独立模型调用的答案差异不能单独归因于包装器；C0 直通行为的确定性证据是 10 题离线逐项比较及单元测试。
- **坏例与归因**：无 benchmark grader/期望答案字段，故本 run 不报告 Pass^1 或 Top 3 Bad Case；这是工具链 smoke，不是准确率评测。
- **轨迹/隔离**：Dev task 10/10，Held-out 0 项读取；`candidate_trace.jsonl` 存在且 0 行（C0 不产生候选），`executed_trajectory.jsonl` 20 行且只记录实际 handler 调用。`request_budget.json` 40 项全 settled，硬上限 ¥3，实际预算估算 ¥0.011993，未触发熔断；Tools JSON 排序启用。
- **连通性失败记录**：受限网络两次独立 run 各有 10 与 1 次 API Timeout/本地参数失败，另一次诊断 run 1 次 Timeout；按未知用量保守预留共 ¥0.018252。1 题网络诊断成功 2 请求 ¥0.000663。上述失败/诊断加正式 40 请求合计保守预留/估算 ¥0.030908；仅正式 run 的成功结算额为 ¥0.011993，平台钱包实际扣款尚未单独核对。正式 run 未受这些失败记录影响，使用新 run_id。
- **代码与验收**：`research/harness/compare_c0.py` 完成 provider 预算接线、4096-token 请求上限、128-token 输出上限、dry-run、结果检查点和幂等轨迹重建。正式网络对照已完成，目标 90/90 测试此前通过；最新脚本 py_compile 和 dry-run 通过。M2 验收完成；M3 未开始。
- **待办**：把 M2 变更纳入 Git 提交并视需要推送；若需主观任务正确率评测，另建明确评分器，避免把本 smoke 当 benchmark 准确率。
