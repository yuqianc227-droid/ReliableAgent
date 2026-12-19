#!/usr/bin/env bash
# run_milestone.sh — ReliableAgent 2.0 一键并行调度脚本（WSL2 / Linux）
set -e

CMD="${1:-python -m research.run_matrix --benchmarks airline,mcpmark_local --modes all --max-cost-rmb 45}"
mkdir -p logs

echo "=========================================="
echo "[1/3] 启动 Codex 只读红线审计 (Read-Only)..."
echo "=========================================="
git diff HEAD~1 | codex exec --sandbox read-only "你是红线审计员。检查以上 diff 是否满足：(1) executed_trajectory 与 candidate_trace 物理分流；(2) Dev 与 Test 严格隔离；(3) 开启 --max-cost-rmb 硬熔断且 Tools JSON sort_keys=True。只输出 PASS 或 BLOCK 及具体行号。"

echo ""
read -p "确认审计 PASS 并启动后台全量实验？(输入 GO 继续): " confirm
if [ "$confirm" != "GO" ]; then
  echo "已中止启动。"
  exit 1
fi

echo "=========================================="
echo "[2/3] 后台挂起实验：$CMD"
echo "=========================================="
TS=$(date +"%Y%m%d_%H%M%S")
LOG_FILE="logs/run_${TS}.log"
nohup bash -c "$CMD" > "$LOG_FILE" 2>&1 &
BG_PID=$!
echo "后台进程已启动 (PID: $BG_PID)，实时日志：tail -f $LOG_FILE"

echo "=========================================="
echo "[3/3] 前台拉起 Codex 只读源码带学模式..."
echo "=========================================="
codex --sandbox read-only "后台实验 (PID: $BG_PID) 已启动。请严格按 AGENTS.md Step 3，锚定最近一次提交的 git diff 文件名与行号，拆解核心算法设计理由与对照组意图，并出 2 道高频面试追问考我。"
