"""Prepare and run a fixed Filesystem pilot in the official MCPMark Docker image."""

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import time
from unittest.mock import patch
from uuid import uuid4

from research.adapters.pilot_budget import PilotBudget
from research.adapters.provider_config import PROVIDERS, provider_from_config
from research.adapters.tau2_adapter import MODEL_ARGS, ROOT, RUNS, git_commit, read_json, write_json, write_jsonl


UPSTREAM = ROOT / "third_party" / "mcpmark"
BENCHMARK_COMMIT = "cd45b7f57923b9b3985467f5139927575f83141c"
IMAGE = "reliable-agent/mcpmark-filesystem:m1"


def select_tasks(tasks_root, limit):
    # Use directory membership only to define the split; the benchmark has no official Dev split.
    ids = sorted(path.parent.relative_to(tasks_root).as_posix()
                 for path in tasks_root.glob("*/*/description.md")
                 if (path.parent / "verify.py").is_file())
    dev = ids[:20]
    if not 1 <= limit <= len(dev) or len(ids) <= len(dev):
        raise ValueError("Invalid pilot limit or insufficient Filesystem tasks")
    return {"split": "local_dev", "task_suite": "standard", "dev_ids": dev,
            "task_ids": dev[:limit], "held_out_count": len(ids) - len(dev), "total_count": len(ids)}


def split_messages(messages):
    """MCPMark writes one SDK-style function call or result per trajectory entry."""
    executed, candidates = [], []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.get("type") == "function_call_output":
            raise ValueError("Orphan MCP function output")
        if message.get("type") != "function_call":
            executed.append(message)
            index += 1
            continue
        calls, replies = [], []
        while index < len(messages) and messages[index].get("type") == "function_call":
            calls.append(messages[index])
            index += 1
        while index < len(messages) and messages[index].get("type") == "function_call_output":
            replies.append(messages[index])
            index += 1
        call_ids = [call["call_id"] for call in calls]
        reply_ids = [reply["call_id"] for reply in replies]
        if (len(set(call_ids)) != len(call_ids) or len(set(reply_ids)) != len(reply_ids)
                or not set(reply_ids) <= set(call_ids)):
            raise ValueError("Invalid MCP tool round")
        executed.extend(call for call in calls if call["call_id"] in reply_ids)
        executed.extend(replies)
        candidates.extend(call for call in calls if call["call_id"] not in reply_ids)
    return executed, candidates


def archive(run_dir, manifest, budget, status):
    executed, candidates, failures = [], [], []
    for task_id in manifest["task_ids"]:
        completed = run_dir / "completed" / (task_id.replace("/", "__") + ".json")
        if not completed.exists():
            continue
        path = run_dir / read_json(completed)["result_path"]
        meta = read_json(path / "meta.json")
        messages, drafts = split_messages(read_json(path / "messages.json"))
        executed.append({"task_id": task_id, "meta": meta, "messages": messages})
        candidates.extend({"task_id": task_id, "reason": "no_environment_response", "call": draft}
                          for draft in drafts)
        result = meta["execution_result"]
        if not result["success"]:
            failures.append({"task_id": task_id, "error_message": result.get("error_message"),
                             "verification_error": result.get("verification_error")})
    write_jsonl(run_dir / "executed.jsonl", executed)
    write_jsonl(run_dir / "candidate_trace.jsonl", candidates)
    passed = sum(row["meta"]["execution_result"]["success"] for row in executed)
    summary = {"status": status, "planned": len(manifest["task_ids"]), "completed": len(executed),
               "passed": passed, "pass^1": passed / len(executed) if executed else None,
               "failures": failures, "candidate_calls": len(candidates), **budget.summary()}
    write_json(run_dir / "summary.json", summary)
    return summary


def run_inside(run_dir, max_new_tasks=None):
    # Docker mounts the pinned upstream at /benchmark and only the run directory is writable.
    import litellm
    from src.evaluator import MCPEvaluator
    from src.mcp_services.filesystem.filesystem_task_manager import FilesystemTask
    from src.model_config import ModelConfig

    config, manifest = (read_json(run_dir / filename) for filename in ("config.yaml", "task_ids.json"))
    provider = provider_from_config(config)
    tasks_root = Path("/benchmark/tasks/filesystem/standard")
    if select_tasks(tasks_root, len(manifest["task_ids"])) != manifest:
        raise ValueError("Mounted benchmark task list differs from the fixed manifest")
    model_config = {"provider": provider.model.split("/", 1)[0], "api_key_var": provider.key_env,
                    "litellm_input_model_name": provider.model}
    budget = PilotBudget(run_dir / "budget.json", Decimal(config["max_cost_rmb"]),
                         MODEL_ARGS["max_tokens"], provider.name)
    completion = budget.wrap_async(litellm.acompletion)

    async def complete(**kwargs):
        # Keep the same model parameters as the airline vanilla arm; no upstream edits.
        for name in ("enforcer_mode", "think_mode", "reasoning_effort"):
            kwargs.pop(name, None)
        kwargs.update(MODEL_ARGS, base_url=provider.base_url)
        return await completion(**kwargs)

    os.environ["FILESYSTEM_TEST_ROOT"] = "/tmp/mcpmark_filesystem"
    runtime_dir = Path("/tmp/mcpmark_runtime")
    runtime_dir.mkdir(exist_ok=True)
    completed = run_dir / "completed"
    completed.mkdir(exist_ok=True)
    pending = [task_id for task_id in manifest["task_ids"]
               if not (completed / (task_id.replace("/", "__") + ".json")).exists()]
    batch = pending[:max_new_tasks]
    status = "partial" if len(batch) < len(pending) else "complete"
    start = time.perf_counter()
    try:
        with patch.dict(ModelConfig.MODEL_CONFIGS, {provider.model_id: model_config}), \
                patch.object(litellm, "acompletion", complete):
            for task_id in batch:
                marker = completed / (task_id.replace("/", "__") + ".json")
                attempt = run_dir / "attempts" / uuid4().hex
                evaluator = MCPEvaluator(mcp_service="filesystem", model=provider.model_id,
                                         output_dir=attempt, exp_name="vanilla", timeout=900,
                                         task_suite="standard", compaction_token=999_999_999)
                category, slug = task_id.split("/", 1)
                task_dir = tasks_root / category / slug
                meta = read_json(task_dir / "meta.json")
                if (meta.get("category_id"), str(meta.get("task_id"))) != (category, slug):
                    raise ValueError("MCPMark task metadata differs from the frozen directory ID")
                task = FilesystemTask(task_instruction_path=task_dir / "description.md",
                                      task_verification_path=task_dir / "verify.py", service="filesystem",
                                      category_id=category, task_id=slug)
                before = len(budget.calls)
                # The official discovery method normally reads every task's metadata, which can
                # include full descriptions. Expose only the frozen task to the official evaluator.
                # Upstream stores per-task backups under its project root. Relocate only that
                # runtime root so the mounted benchmark remains read-only.
                with patch.object(evaluator.task_manager, "discover_all_tasks", return_value=[task]), \
                        patch.object(evaluator.state_manager, "_get_project_root", return_value=runtime_dir):
                    evaluator.run_evaluation(task_id)
                if budget.halted:
                    status = "budget_stopped"
                    break
                if len(budget.calls) == before:
                    status = "infrastructure_blocked"
                    break
                path = evaluator.base_experiment_dir / task_id.replace("/", "__")
                # Only mark complete after the official result and trajectory are both readable.
                read_json(path / "meta.json")
                split_messages(read_json(path / "messages.json"))
                write_json(marker, {"result_path": path.relative_to(run_dir).as_posix()})
                archive(run_dir, manifest, budget, "running")
    except BaseException:
        archive(run_dir, manifest, budget, "interrupted")
        raise
    summary = archive(run_dir, manifest, budget, status)
    summary["session_elapsed_seconds"] = time.perf_counter() - start
    write_json(run_dir / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if status in ("complete", "partial") else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--max-cost-rmb", type=Decimal, required=True)
    parser.add_argument("--provider", choices=tuple(PROVIDERS), default="deepseek")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--max-new-tasks", type=int, help="Run a smoke subset within the frozen pilot budget")
    parser.add_argument("--image", default=IMAGE, help="MCPMark runtime image; pinned by ID on first execution")
    args = parser.parse_args(argv)
    provider = PROVIDERS[args.provider]
    if not args.max_cost_rmb.is_finite() or args.max_cost_rmb <= 0:
        parser.error("--max-cost-rmb must be finite and positive")
    if args.max_new_tasks is not None and not 1 <= args.max_new_tasks <= args.limit:
        parser.error("--max-new-tasks must be between 1 and --limit")
    if not args.dry_run and not os.environ.get(provider.key_env, "").strip():
        parser.error(f"Set {provider.key_env} before an online run")
    run_id = args.run_id or f"m1_mcpmark_{uuid4().hex[:12]}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", run_id):
        parser.error("Invalid run ID")
    if git_commit(UPSTREAM) != BENCHMARK_COMMIT or subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=UPSTREAM, text=True
    ):
        parser.error("The pinned MCPMark checkout must be clean")
    manifest = select_tasks(UPSTREAM / "tasks" / "filesystem" / "standard", args.limit)
    config = {"run_id": run_id, "git_commit": git_commit(ROOT), "benchmark_commit": BENCHMARK_COMMIT,
              "mode": "vanilla", **provider.manifest(), "model_parameters": MODEL_ARGS, "image": args.image,
              "max_cost_rmb": str(args.max_cost_rmb.normalize())}
    from filelock import FileLock

    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(str(run_dir / ".run.lock"), timeout=0):
        for filename, value in (("config.yaml", config), ("task_ids.json", manifest)):
            path = run_dir / filename
            if path.exists() and read_json(path) != value:
                parser.error(f"Resume configuration differs from {filename}")
            if not path.exists():
                write_json(path, value)
        if args.dry_run:
            budget = PilotBudget(run_dir / "budget.json", args.max_cost_rmb, MODEL_ARGS["max_tokens"], provider.name)
            summary_path = run_dir / "summary.json"
            summary = read_json(summary_path) if summary_path.exists() else archive(run_dir, manifest, budget, "dry_run")
            print(json.dumps({"run_id": run_id, "dry_run": True, **summary}, indent=2))
            return 0
        image_id = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", args.image],
                                           text=True).strip()
        image_path = run_dir / "image_id.json"
        if image_path.exists() and read_json(image_path) != image_id:
            parser.error("Docker image differs from the previous session")
        write_json(image_path, image_id)
        command = ["docker", "run", "--rm", "--memory=4g", "--cpus=2", "--workdir=/benchmark",
                   "--env", provider.key_env, "--env", "PYTHONPATH=/reliable:/benchmark",
                   "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "LITELLM_LOCAL_MODEL_COST_MAP=True",
                   "--mount", f"type=bind,source={UPSTREAM},target=/benchmark,readonly",
                   "--mount", f"type=bind,source={ROOT / 'research' / 'adapters'},target=/reliable/research/adapters,readonly",
                   "--mount", f"type=bind,source={run_dir},target=/run/pilot",
                   image_id, "python", "-B", "-c",
                   # The pinned LiteLLM version can leave background threads alive after a completed
                   # response. The isolated container may exit once run_inside has persisted results.
                   "from pathlib import Path; import os, sys; from research.adapters.mcpmark_adapter import run_inside; "
                   "code = run_inside(Path('/run/pilot'), int(sys.argv[1]) or None); "
                   "sys.stdout.flush(); sys.stderr.flush(); os._exit(code)",
                   str(args.max_new_tasks or 0)]
        return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
