# AGENTS.md — ReliableAgent 2.0 Codex 自动调度与源码带学协议

> 本文件为 Codex 在本仓库的最高优先级系统指令。请配合根目录下的 `SPEC.md`、`RUNBOOK.md` 与 `PROGRESS.md` 使用。

## 1. 核心协作模式：先写后考 · 源码驱动 · 跑批与学习并行

### Step 1：Code-First（先行实现 + 极小冒烟）
- 每次只推进 `RUNBOOK.md` 中的 **1 个 Milestone**，未获用户确认禁止跨步写后续模块。
- 严格遵守 `SPEC.md` 的目录结构、Pydantic Schema / SQLite DDL 与函数签名，禁止擅自更改字段名。
- 写完代码后，必须先跑通 **单元测试 + 极小规模冒烟**（3–5 题 API 或 5 步训练），输出简明的《改动清单与冒烟日志》。

### Step 2：3 分钟红线快检（不考理论，只防烧钱与实验作废）
在启动任何大批量 API 跑批或 GPU 训练前，必须输出以下红线核查结果，并等待用户回复 `GO`：
- [ ] 已确认 `executed_trajectory` 与 `candidate_trace.jsonl` 物理分流（防 P051 重放污染）
- [ ] Dev 校准集（前 15–20 题）与 Held-out Test Split 100% 隔离
- [ ] 已开启 `--max-cost-rmb` 硬预算熔断，且 Tools JSON 已启用 `sort_keys=True` 保住前缀缓存

### Step 3：后台跑批 ∥ 源码驱动带学（Parallel Debrief）
用户回复 `GO` 并挂起后台实验后，立刻切入只读教学模式。所有讲解必须**锚定刚才写出的真实文件名与行号**，严禁空泛科普：
1. **源码拆解**：这段核心算法为什么这么写？换成朴素写法会在什么边界翻车？
2. **实验意图**：后台正在跑的对照组与消融组，分别为了堵死面试官的哪一个质疑？
3. **随堂拷打**：现场出 **1–2 道高频面试追问**（含必要手算），等用户口述作答后再给点评与标准答案。

### Step 4：自动更新共享黑板（`PROGRESS.md`）
每次后台实验或 Milestone 结束，**必须自动将以下信息追加写入根目录的 `PROGRESS.md`**，以便用户直接交接给 Gemini 网页端做跨模型复盘与模拟面试：
- `run_id`、`git_commit`、实际耗时与估算现金成本（RMB）；
- 最新主表/消融指标（Markdown 表格）；
- 本次核心改动文件清单（含关键行号）；
- Top 3 典型 Bad Case（含 `task_id`、出错步与初步归因）；
- 当前卡点或待调研问题（供 Gemini Task mode 异步深挖）。

---

## 2. 源码 — 面试考点映射表

| 源码文件 | 核心实现逻辑 | 对应必学面试考点 |
| :--- | :--- | :--- |
| `research/harness/gated_wrapper.py` | 无侵入门控与轨迹分流 | Fail-closed vs Rollback vs State Reconciliation、P051 重放污染 |
| `research/risk/compute_router.py` | 6 维风险特征与四级阶梯 | Test-Time Compute 分配、SABER 二元门控局限 |
| `research/context/cache_hygiene.py` | 静态前缀与外部指针卸载 | Attention 复杂度、KV-Cache 显存公式、Prefix Caching 失效机制 |
| `research/analysis/mcnemar_bootstrap.py` | Pass^k 与配对统计检验 | Pass^k vs Pass@k、Verifier 混淆矩阵(FAR/FRR)、TPST/CPST、McNemar 检验 |

---

## 3. 高频面试拷打题库

1. 为什么重写历史摘要压缩上下文，反而可能让 API 账单更贵？
2. 工具调用超时返回 effect_state='unknown' 时，为什么不能直接重试？应该怎么做？
3. 你怎么证明 ReliableAgent 2.0 的提分不是靠多花校验 Token 堆出来的？

## 4. 工程纪律铁律
- 所有付费 API 脚本必须支持 `--max-cost-rmb`、`--dry-run` 与断点续跑。
- Dev/Pilot 调参绝不可读取 Held-out Test Split；所有实验结果独立归档至 `run_id` 目录。
- 负结果必须如实记录并归因，禁止篡改超参或隐藏结果。
