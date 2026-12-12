# 项目状态

## V0.2.2 — Lesson 02 请求前预算

- Python 3.12.16，Conda 环境 `reliable-agent`，OpenAI SDK 2.2.0，tiktoken 0.14.0。
- Full History 与 Sliding Window 可选注入。旧调用默认保持全量历史；启用预算后，本地拒绝与实际 API 消耗分别统计。
- 本地基线为 GitHub V0.2.1 提交 `5999b7a2ab728f5b1f611ae51a074bc586fd7ab9`。从基线快照独立运行原有 9 项测试，全部通过。V0.2.2 共 22 项离线测试通过。
- E11 使用 23 条已记录真实请求，另有 1 条缺少 prompt Token。MAE 27.83 Token、MAPE 36.90%、最大绝对误差 156 Token、低估 0 条。结果追加在本地 `results/lesson02_calibration.jsonl`。
- E09 和 E05 已完成离线验证，各有 12 次计划 API 调用，实际尚未运行。E11 只读历史日志，不产生模型请求。
- 本轮版本管理与实验产物均保留在本地。

## V0.2.1 — 真实实验补记

V0.2.1 已开展真实实验。本地 V0.2.1 上下文日志中 E06、E07、E08 合计 15 条成功 API 记录，交互日志有 4 条成功 API 记录。Lesson 01 日志有 4 条成功及 1 条失败。原始实验日志已保留。
