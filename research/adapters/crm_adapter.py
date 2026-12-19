"""Pinned CRM-Agent-Bench Dev pilot with a shared pre-request budget fuse."""

from __future__ import annotations

import argparse
import asyncio
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

import yaml

from research.adapters.pilot_budget import PilotBudget
from research.adapters.provider_config import PROVIDERS
from research.adapters.tau2_adapter import ROOT, RUNS, git_commit, read_json, write_json, write_jsonl

UPSTREAM = ROOT / "third_party" / "crm-agent-bench"
UPSTREAM_COMMIT = "08d474628c2e4bd287b84bd7fb49f8d8e4ec316f"
MODEL_ARGS = {"max_tokens": 4096, "num_retries": 0, "stream": False, "temperature": 0.0}


def select_dev(domain: str, limit: int) -> tuple[list[dict], dict]:
    """Freeze a 20-task Dev calibration set and a smaller Pilot prefix within it."""
    manifest = yaml.safe_load((UPSTREAM / "benchmark" / "benchmark.yaml").read_text(encoding="utf-8"))
    domain_spec = manifest["domains"][domain]
    source = UPSTREAM / domain_spec["tasks"]
    catalog = yaml.safe_load(source.read_text(encoding="utf-8"))
    tasks = catalog["tasks"]
    dev_size = 20
    if not isinstance(tasks, list) or not 1 <= limit <= dev_size or dev_size >= len(tasks):
        raise ValueError("CRM pilot limit must be 1..20 and the domain must contain >20 tasks")
    selected = tasks[:limit]
    dev_ids = [item["id"] for item in tasks[:dev_size]]
    ids = [item["id"] for item in selected]
    if len(set(ids)) != limit:
        raise ValueError("Canonical CRM task IDs must be unique")
    manifest_data = {
        "benchmark_commit": UPSTREAM_COMMIT,
        "benchmark_version": manifest["benchmark_version"],
        "dataset_version": manifest["dataset_version"],
        "domain": domain,
        "source_tasks_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "dev_ids": dev_ids,
        "dev_calibration_count": dev_size,
        "task_ids": ids,
        "held_out_count": 555 - dev_size,
        "domain_held_out_count": len(tasks) - dev_size,
        "total_benchmark_count": 555,
        "total_domain_count": len(tasks),
        "split": "first_20_canonical_tasks_dev_pilot_prefix",
    }
    return selected, manifest_data


async def _run(run_dir: Path, max_turns: int) -> dict:
    import litellm
    import harness.llm
    from harness.bench_runner import run_benchmark

    config = read_json(run_dir / "config.yaml")
    manifest = read_json(run_dir / "task_ids.json")
    budget = PilotBudget(run_dir / "budget.json", Decimal(config["max_cost_rmb"]),
                         MODEL_ARGS["max_tokens"], "gpuhome")
    original_completion = litellm.acompletion
    completion = budget.wrap_async(original_completion)
    start_time = time.perf_counter()

    async def budgeted_completion(**kwargs):
        kwargs.setdefault("num_retries", 0)
        return await completion(**kwargs)

    litellm.acompletion = budgeted_completion
    os.environ.update({
        "LLM_PROVIDER": "litellm", "LLM_MODEL": config["model"],
        "LLM_BASE_URL": config["base_url"], "LLM_API_KEY": os.environ["GPUHOME_API_KEY"],
        "USER_LLM_PROVIDER": "litellm", "USER_LLM_MODEL": config["model"],
        "USER_LLM_BASE_URL": config["base_url"], "USER_LLM_API_KEY": os.environ["GPUHOME_API_KEY"],
        "JUDGE_LLM_PROVIDER": "litellm", "JUDGE_LLM_MODEL": config["model"],
        "JUDGE_LLM_BASE_URL": config["base_url"], "JUDGE_LLM_API_KEY": os.environ["GPUHOME_API_KEY"],
        "LLM_REASONING_EFFORT": "", "USER_LLM_REASONING_EFFORT": "",
        "JUDGE_LLM_REASONING_EFFORT": "",
        "LLM_MAX_TOKENS": str(MODEL_ARGS["max_tokens"]),
        "USER_MAX_TOKENS": str(MODEL_ARGS["max_tokens"]),
        "JUDGE_MAX_TOKENS": str(MODEL_ARGS["max_tokens"]),
        "JUDGE_MAX_ATTEMPTS": "1", "JUDGE_CACHE_ENABLED": "false",
        "LITELLM_NUM_RETRIES": "0", "LITELLM_REQUEST_TIMEOUT": "90",
    })
    sys.path.insert(0, str(UPSTREAM / "src"))
    try:
        trace_root = run_dir / "task_runs"
        trace_root.mkdir(exist_ok=True)
        for task_id in manifest["task_ids"]:
            task_dir = trace_root / task_id.replace("/", "__")
            result_path = task_dir / "trace.json"
            if result_path.exists():
                continue
            task_dir.mkdir(parents=True, exist_ok=True)
            traces = await run_benchmark(
                tasks_path=str(run_dir / "tasks.yaml"),
                config_path=str(UPSTREAM / "src" / "agents" / f"{manifest['domain']}.yaml"),
                output_dir=str(task_dir / "bench_output"),
                max_turns=max_turns,
                filter_tasks=[task_id],
                trials=1,
                base_seed=int(config["seed"]),
            )
            if traces:
                trace = traces[0]
                payload = trace.__dict__
                result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            if budget.halted:
                break
    finally:
        litellm.acompletion = original_completion
    from harness.bench_runner import ConversationTrace, _trace_task_success
    rows = [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((run_dir / "task_runs").rglob("trace.json"))]
    write_jsonl(run_dir / "executed.jsonl", rows)
    write_jsonl(run_dir / "candidate_trace.jsonl", [])
    outcomes = [_trace_task_success(ConversationTrace(**row)) for row in rows]
    passed = sum(outcome is True for outcome in outcomes)
    eligible = sum(outcome is not None for outcome in outcomes)
    status = "budget_stopped" if budget.halted else ("complete" if len(rows) == len(manifest["task_ids"]) else "partial")
    previous_summary_path = run_dir / "summary.json"
    previous_elapsed = 0.0
    if previous_summary_path.exists():
        previous_elapsed = float(read_json(previous_summary_path).get("session_elapsed_seconds", 0.0))
    log_path = run_dir / "online.log"
    log_elapsed = (log_path.stat().st_mtime - log_path.stat().st_ctime) if log_path.exists() else 0.0
    summary = {"status": status, "planned": len(manifest["task_ids"]),
               "completed": len(rows), "passed": passed,
               "eligible": eligible, "excluded_infrastructure": len(rows) - eligible,
               "pass^1": passed / eligible if eligible else None,
               "model_requests": len(budget.calls),
               "session_elapsed_seconds": max(previous_elapsed, log_elapsed, time.perf_counter() - start_time),
               **budget.summary()}
    write_json(run_dir / "summary.json", summary)
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", default="customer_support")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--max-turns", type=int, default=15)
    parser.add_argument("--max-cost-rmb", type=Decimal, required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not UPSTREAM.is_dir() or not (UPSTREAM / ".git").is_dir():
        parser.error("Pinned CRM-Agent-Bench checkout is missing")
    import subprocess
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=UPSTREAM, text=True).strip() != UPSTREAM_COMMIT:
        parser.error("CRM-Agent-Bench checkout is not at the pinned commit")
    selected, task_manifest = select_dev(args.domain, args.limit)
    run_id = args.run_id or f"m1_crm_{uuid4().hex[:12]}"
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    provider = PROVIDERS["gpuhome"]
    if not args.max_cost_rmb.is_finite() or args.max_cost_rmb <= 0:
        parser.error("--max-cost-rmb must be finite and positive")
    config = {"run_id": run_id, "git_commit": git_commit(ROOT),
              "benchmark_commit": UPSTREAM_COMMIT, "domain": args.domain,
              "model": provider.model, "base_url": provider.base_url,
              "api_key_env": provider.key_env, "pricing": provider.pricing,
              "model_parameters": MODEL_ARGS, "seed": 300,
              "max_turns": args.max_turns, "max_cost_rmb": str(args.max_cost_rmb.normalize())}
    config_path, task_path, ids_path = (run_dir / name for name in ("config.yaml", "tasks.yaml", "task_ids.json"))
    if config_path.exists() and read_json(config_path) != config:
        parser.error("Immutable CRM run configuration differs")
    if ids_path.exists() and read_json(ids_path) != task_manifest:
        parser.error("Immutable CRM task split differs")
    if not config_path.exists():
        write_json(config_path, config)
        write_json(ids_path, task_manifest)
        task_path.write_text(yaml.safe_dump({"tasks": selected}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    if args.dry_run:
        print(json.dumps({"run_id": run_id, "dry_run": True, **task_manifest}, ensure_ascii=False, indent=2))
        return 0
    if not os.environ.get(provider.key_env, "").strip():
        parser.error(f"Set {provider.key_env} before an online run")
    try:
        from filelock import FileLock
        with FileLock(str(run_dir / ".run.lock"), timeout=0):
            result = asyncio.run(_run(run_dir, args.max_turns))
    except Exception as exc:
        parser.error(str(exc))
    print(json.dumps({"run_id": run_id, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
