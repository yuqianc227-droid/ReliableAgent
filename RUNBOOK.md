# RUNBOOK.md — ReliableAgent 2.0 原子级分步操作手册

## Milestone 1 (Day 1–2): 冻结基线与 Pilot 饱和度检测
- **执行命令**：
  - `python -m research.adapters.tau2_adapter --domain airline --split train --limit 10 --mode vanilla --max-cost-rmb 3`
  - WSL2+Docker 启动 MCPMark Filesystem 10 题 Pilot
- **冒烟验收**：至少 1 个主战场基线 Pass^1 落在 `45%–75%` 区间；输出 10 条失败轨迹的初步归类。
- **止损分支**：若 MCPMark Docker 卡死超 4h 或基线 >75% 饱和，立即切换至 `CRM-Agent-Bench`。

## Milestone 2 (Day 3–4): GatedAgent 无侵入包装 + 30 组故障注入单测
- **执行命令**：
  - `pytest tests/test_gated_splitter.py tests/test_fault_injection_30.py -v`
  - 在 10 题上运行 `mode=vanilla` 与 `mode=gated_off (C0)` 核对零干扰等价性。
- **冒烟验收**：单测 100% 通过；被拒草稿数为 0 泄漏至 `executed_trajectory`。

## Milestone 3 (Day 5–6): 四级风险路由器 + Tier 1/2/3 + CacheHygiene
- **执行命令**：
  - 在 Dev 前 15–20 题跑通 `reliable_v2` 冒烟，检查 `prompt_cache_hit_tokens / prompt_tokens`。
- **冒烟验收**：Tier 1 零成本拦截 >= 1 类真实错误；前缀缓存命中率 >= 70%。

## Milestone 4 (Day 7–9): 7 组全量对照与消融实验（后台跑批 ∥ 并行学习）
- **后台命令**（建议非高峰时段执行）：
  - `python -m research.run_matrix --benchmarks airline,mcpmark_local --modes all --max-cost-rmb 45`
- **验收**：产出 7 组配对结果、Verifier 混淆矩阵（FAR/FRR）与 CPST/TPST。

## Milestone 5 (Day 10–11): Pass^4 稳定性复测与 Retail 零回归
- **后台命令**：在 30 难题子集补跑 3 轮算 `Pass^4`；在 `tau2-Retail Test` 跑零回归验证。
- **统计命令**：`python -m research.analysis.mcnemar_bootstrap --exp-dir experiments/v2`

## Milestone 6 (Day 12): 封版与面试交付
- 输出带 95% CI 主表、帕累托图、`LIMITATIONS.md`，打 `v2.0.0` Tag。
