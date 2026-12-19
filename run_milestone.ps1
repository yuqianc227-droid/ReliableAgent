# run_milestone.ps1 — ReliableAgent 2.0 一键并行调度脚本（Windows PowerShell）
param(
    [string]$Cmd = "python -m research.run_matrix --benchmarks airline,mcpmark_local --modes all --max-cost-rmb 45"
)

New-Item -ItemType Directory -Force -Path "logs" | Out-Null

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "[1/3] 启动 Codex 只读红线审计 (Read-Only)..." -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
git diff HEAD~1 | codex exec --sandbox read-only "你是红线审计员。检查以上 diff 是否满足：(1) executed_trajectory 与 candidate_trace 物理分流；(2) Dev 与 Test 严格隔离；(3) 开启 --max-cost-rmb 硬熔断且 Tools JSON sort_keys=True。只输出 PASS 或 BLOCK 及具体行号。"

$confirm = Read-Host "`n确认审计 PASS 并启动后台全量实验？(输入 GO 继续)"
if ($confirm -ne "GO") {
    Write-Host "已中止启动。" -ForegroundColor Yellow
    exit 1
}

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "[2/3] 后台挂起实验：$Cmd" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$logFile = "logs\run_$ts.log"
$job = Start-Job -ScriptBlock {
    param($c, $l)
    Invoke-Expression "$c *> $l"
} -ArgumentList $Cmd, $logFile
Write-Host "后台 Job 已启动 (JobId: $($job.Id))，实时日志：Get-Content $logFile -Wait" -ForegroundColor Green

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "[3/3] 前台拉起 Codex 只读源码带学模式..." -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
codex --sandbox read-only "后台实验 (JobId: $($job.Id)) 已启动。请严格按 AGENTS.md Step 3，锚定最近一次提交的 git diff 文件名与行号，拆解核心算法设计理由与对照组意图，并出 2 道高频面试追问考我。"
