# SPEC.md — ReliableAgent 2.0 代码级设计规格书

## 1. 目标与核心抽象
在既有 `src/`（V0.1–V0.6：`LLMClient`, `StructuredOutputPipeline`, `ToolProtocol`, `ToolAwareContextManager`）之上，构建领域无关的推理时风险感知验证与计算分配框架。

## 2. 目录结构
```text
ReliableAgent/
├── src/                                  # 冻结 V0.1-V0.5 基础组件
├── research/
│   ├── schemas.py                        # 统一 Pydantic Schema（CandidateAction, RiskFeatures, VerificationResult）
│   ├── harness/gated_wrapper.py          # 无侵入 GatedAgent 包装层 + 候选/执行轨迹分流
│   ├── state/constraint_state.py         # 显式目标约束与证据账本
│   ├── risk/compute_router.py            # 6 维连续风险特征与四级计算路由器
│   ├── verification/
│   │   ├── tier1_deterministic.py        # 零成本确定性程序校验（极值/状态前提/实体范围）
│   │   ├── tier2_llm_verifier.py         # 复用 V0.3 StructuredOutputPipeline 的语义裁决
│   │   └── tier3_repair.py               # 定向反思与动作修复（max_retries=2）
│   ├── context/cache_hygiene.py          # 前缀冻结(sort_keys=True) + 外部 SQLite 指针卸载 + 块级裁剪
│   ├── adapters/
│   │   ├── tau2_adapter.py               # τ²-Bench-Verified Airline/Retail 适配器
│   │   └── mcpmark_adapter.py            # MCPMark Filesystem/PG 适配器（或 crm_adapter.py）
│   └── analysis/
│       ├── mcnemar_bootstrap.py          # Pass^k、McNemar 精确检验、Paired Bootstrap 95% CI
│       └── pareto_plot.py                # 准确率 - CPST/TPST 帕累托前沿绘图
├── tests/
│   ├── test_gated_splitter.py            # 验证被拒草稿绝不进入 executed_trajectory
│   └── test_fault_injection_30.py        # 30 组 MockRetail 确定性故障注入单测
└── experiments/v2/                       # run_id/{config.yaml, task_ids.json, executed.jsonl, candidate.jsonl}
```

## 3. 核心数据结构与接口契约 (`research/schemas.py`)
```python
from typing import Literal, Optional, Any
from pydantic import BaseModel, Field

class RiskFeatures(BaseModel):
    s_sev: float = Field(ge=0.0, le=1.0)      # 操作破坏等级（只读=0, 可逆写=0.5, 不可逆写=1.0）
    g_evid: float = Field(ge=0.0, le=1.0)     # 关键参数在历史 observed_entities 中的缺失比例
    c_conf: int = Field(ge=0, le=1)           # 高风险写操作是否缺少用户明确授权 (1=缺失)
    n_ent: int = Field(ge=1)                  # 本次动作影响的实体数量
    e_hist: float = Field(ge=0.0, le=1.0)     # 同类工具历史报错率
    b_rem: float = Field(ge=0.0, le=1.0)      # 剩余步数/Token 预算比

class RouterDecision(BaseModel):
    risk_score: float
    tier: Literal[0, 1, 2, 3]                 # 0=直通, 1=程序校验, 2=LLM语义校验, 3=反思修复
    features: RiskFeatures

class VerificationVerdict(BaseModel):
    gate_passed: bool                         # 校验门是否放行
    tier_used: int
    violation_type: Optional[str] = None      # e.g. "price_compare_err", "scope_drift", "missing_confirm"
    repair_hint: Optional[str] = None
```

## 4. 核心算法伪代码
```python
# research/risk/compute_router.py
def compute_risk(f: RiskFeatures, w: dict) -> float:
    return (
        w["w1"] * f.s_sev
        + w["w2"] * f.g_evid
        + w["w3"] * f.c_conf
        + w["w4"] * (1.0 if f.n_ent > 1 else 0.0)
        + w["w5"] * f.e_hist
        - w["w6"] * (1.0 - f.b_rem)
    )

# research/harness/gated_wrapper.py (遵循 arXiv:2611.14581v1 三原则)
# 1. 不修改上游 Benchmark 源码
# 2. 被拒/修复前草稿仅写 candidate_trace.jsonl，绝不写入 executed_trajectory
# 3. 门控终止走官方正常终止路径
```

## 5. 必跑 7 组对照矩阵
1. `vanilla` (C0 关闭门控)
2. `always_verify` (每步触发 Tier 2)
3. `saber_mutation` (仅二元 `is_mutating` 触发)
4. `random_gated` (Compute-Matched Control：等额外校验预算随机门控)
5. `reliable_v2` (完整四级路由 + 证据账本 + 缓存亲和上下文)
6. `ablation_no_evidence` (移除 `g_evid` 与 `ConstraintState`)
7. `ablation_no_tier1` (移除零成本 Tier 1 确定性程序校验)
