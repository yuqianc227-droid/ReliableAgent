# GEMINI_PROMPTS.md — ReliableAgent 2.0 Gemini 网页端协同提示词

> 每次 Codex 跑完一个 Milestone 并自动更新 `PROGRESS.md` 后，直接复制下方对应提示词 + 上传/粘贴 `PROGRESS.md` 给 Gemini 网页端。

---

## 1. 严苛面试官 & 跨模型实验复盘（粘贴到 Gemini Chat mode）

```text
我正在推进求职项目【ReliableAgent 2.0】，以下是最新同步的 PROGRESS.md（含刚跑完的实验主表、改动文件与 Top 3 Bad Cases）。

请你扮演字节/阿里/腾讯的大厂 Agent 算法终面面试官，对我进行一轮高强度复盘：
1. **实验与归因挑刺**：指出我当前实验设计、统计口径或 Bad Case 归因中最致命的 2 个漏洞或隐患；
2. **底层原理连环追问**：结合本阶段重点（Fail-closed vs 回滚 vs 状态核对、KV-Cache Prefix Caching 计费、Pass^k vs Pass@k、Verifier FAR/FRR 与等预算随机对照），对我提出 3 个层层递进的深挖问题（一次只问 1 题，等我回答后再追问并点评）；
3. **下一步决策建议**：告诉我下一个 Milestone 最应该优先改哪一处，以及是否需要触发止损分支。
```

---

## 2. 异步前沿情报员 & 卡点破局（粘贴到 Gemini Task mode）

```text
我在推进【ReliableAgent 2.0】时遇到了以下具体卡点（见下方 PROGRESS.md 中的卡点描述）：
[在此粘贴卡点或负结果现象]

请你在后台帮我深度调研 2025–2026 年最新的 arXiv 论文、GitHub 开源实现和工业界实践（重点关注：推理时测试计算分配（Test-Time Compute）、Mutation-gated Verification、KV-Cache 亲和上下文压缩与 MCPMark/CRM-Agent-Bench 最新进展），并输出一份可直接交回给本地 Codex 落地的《排障与改进方案》，包含：
1. 3 个最可能的根因假设及对应的低成本诊断验证方法；
2. 具体的算法/超参/工程改动建议（附参考论文或开源仓库）；
3. 改完后应该补哪一组对照实验来验证有效。
```

---

## 3. 简历 STAR 提炼（全部 Milestone 封版后粘贴到 Gemini Chat mode）

```text
【ReliableAgent 2.0】已全部封版，这是完整的 PROGRESS.md 最终实测数据。
请帮我提炼 3 条面向「Agent 算法/后训练实习岗」的简历 STAR 描述：
- 严格基于实测数字，禁止夸大或编造；
- 突出“问题定义 -> 核心方法/创新 -> 严谨对照与显著性指标（含成本/效率收益）”；
- 顺便列出面试官看到这 3 条简历后最可能先问的 5 个问题。
```
