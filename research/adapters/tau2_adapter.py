"""Milestone 1: budgeted, resumable vanilla pilots using the official tau2 runner."""

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import subprocess
import time
from unittest.mock import patch
from uuid import uuid4

from research.adapters.pilot_budget import BudgetStop, PilotBudget
from research.adapters.provider_config import PROVIDERS, provider_from_config


ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / "third_party" / "tau2-bench-verified"
DATA = UPSTREAM / "data"
RUNS = ROOT / "experiments" / "v2"
UPSTREAM_COMMIT = "864350a8971a8f8ee9e7b8472e2edc380a806b0c"
DEV_SIZE = 20
MODEL = PROVIDERS["deepseek"].model
MODEL_ARGS = {"thinking": {"type": "disabled"}, "temperature": 0.0,
              "stream": False, "num_retries": 0, "max_tokens": 4096}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_text(path, text):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def write_json(path, obj):
    atomic_text(path, json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n")


def write_jsonl(path, rows):
    atomic_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def git_commit(path):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()


def select_dev(domain, limit):
    path = DATA / "tau2" / "domains" / domain / "split_tasks.json"
    splits = read_json(path)
    train, test, base = (splits[key] for key in ("train", "test", "base"))
    if any(len(ids) != len(set(ids)) for ids in (train, test, base)):
        raise ValueError("Duplicate task IDs in official splits")
    if set(train) & set(test) or set(train) | set(test) != set(base):
        raise ValueError("Official train/test split isolation failed")
    dev = train[:DEV_SIZE]
    if not 1 <= limit <= len(dev):
        raise ValueError(f"Pilot limit must be between 1 and {len(dev)}")
    return {"split": "train", "dev_ids": dev, "task_ids": dev[:limit],
            "train_count": len(train), "held_out_count": len(test),
            "split_sha256": sha256(path.read_bytes()).hexdigest()}


def selected_tasks(domain, ids):
    """Only selected train rows become official Task objects or enter evaluation."""
    from tau2.data_model.tasks import Task

    rows = read_json(DATA / "tau2" / "domains" / domain / "tasks.json")
    selected = [row for row in rows if row["id"] in ids]
    if len(selected) != len(ids) or {row["id"] for row in selected} != set(ids):
        raise ValueError("Selected task IDs missing or duplicated in the task file")
    return {row["id"]: Task.model_validate(row) for row in selected}


def preflight():
    if git_commit(UPSTREAM) != UPSTREAM_COMMIT or subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=UPSTREAM, text=True
    ):
        raise ValueError("The pinned tau2 checkout must be clean")
    os.environ["TAU2_DATA_DIR"] = str(DATA)
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"


def split_trajectory(messages):
    """Separate unmatched proposals from tool calls with recorded environment replies."""
    executed, candidates = [], []
    index = 0
    while index < len(messages):
        message = messages[index]
        calls = message.get("tool_calls") or []
        if not calls:
            if message["role"] == "tool":
                raise ValueError("Orphan environment response in official trajectory")
            executed.append(message)
            index += 1
            continue
        index += 1
        replies = []
        while index < len(messages) and messages[index]["role"] == "tool":
            replies.append(messages[index])
            index += 1
        call_ids = [call["id"] for call in calls]
        reply_ids = [reply["id"] for reply in replies]
        if len(set(call_ids)) != len(call_ids) or len(set(reply_ids)) != len(reply_ids):
            raise ValueError("Duplicate tool call or result IDs in a tool round")
        if not set(reply_ids) <= set(call_ids) or any(
            reply.get("requestor", message["role"]) != message["role"] for reply in replies
        ):
            raise ValueError("Environment response without matching call")
        matched = [call for call in calls if call["id"] in reply_ids]
        rejected = [call for call in calls if call["id"] not in reply_ids]
        if rejected:
            candidates.append({"turn_idx": message.get("turn_idx"), "role": message["role"],
                               "tool_calls": rejected, "reason": "no_environment_response"})
        if matched or message.get("content"):
            # Raw model output can also embed candidate calls, so retain it only in official JSON.
            executed.append({**message, "tool_calls": matched or None, "raw_data": None})
            executed.extend(replies)
    return executed, candidates


def archive(run_dir, task_ids, budget, *, status):
    executed_rows, candidate_rows, failures = [], [], []
    official = run_dir / "official"
    for task_id in task_ids:
        path = official / f"{task_id}.json"
        if not path.is_file():
            continue
        simulation = read_json(path)
        messages, candidates = split_trajectory(simulation["messages"])
        reward_info = simulation["reward_info"]
        executed_rows.append({**simulation, "messages": messages})
        candidate_rows.extend({"task_id": task_id, **candidate} for candidate in candidates)
        if reward_info["reward"] != 1.0:
            breakdown = reward_info.get("reward_breakdown") or {}
            failed_checks = [key for key, value in breakdown.items()
                             if isinstance(value, (int, float)) and value < 1]
            error_steps = [m.get("turn_idx", i) for i, m in enumerate(messages)
                           if m.get("role") == "tool" and m.get("error")]
            failures.append({"task_id": task_id, "reward": reward_info["reward"],
                             "termination_reason": simulation["termination_reason"],
                             "error_steps": error_steps, "failed_reward_components": failed_checks,
                             "attribution": "+".join(failed_checks) or simulation["termination_reason"]})
    write_jsonl(run_dir / "executed.jsonl", executed_rows)
    write_jsonl(run_dir / "candidate_trace.jsonl", candidate_rows)
    passed = sum(row["reward_info"]["reward"] == 1.0 for row in executed_rows)
    summary = {"status": status, "completed": len(executed_rows), "planned": len(task_ids),
               "passed": passed, "pass^1": passed / len(executed_rows) if executed_rows else None,
               "candidate_calls": sum(len(row["tool_calls"]) for row in candidate_rows),
               "failure_categories": dict(Counter(row["attribution"] for row in failures)),
               "failures": failures, **budget.summary()}
    write_json(run_dir / "summary.json", summary)
    return summary


def run_pilot(run_dir, config, manifest, budget, max_new_tasks=None):
    from tau2.config import LLM_CACHE_ENABLED
    from tau2.evaluator.evaluator import EvaluationType
    from tau2.run import run_task
    from tau2.utils import llm_utils

    if LLM_CACHE_ENABLED or llm_utils.litellm.cache is not None:
        raise ValueError("Local LiteLLM cache must be disabled for the vanilla pilot")
    provider = provider_from_config(config)
    if budget.provider != provider:
        raise ValueError("Budget and run provider do not match")
    ids = manifest["task_ids"]
    tasks = selected_tasks(config["domain"], ids)
    seed = random.Random(config["seed"]).randint(0, 1000000)
    pending = [task_id for task_id in ids if not (run_dir / "official" / f"{task_id}.json").exists()]
    batch = pending[:max_new_tasks]
    status = "partial" if len(batch) < len(pending) else "complete"
    try:
        with patch.object(llm_utils, "completion", budget.wrap(llm_utils.completion)):
            for task_id in batch:
                path = run_dir / "official" / f"{task_id}.json"
                simulation = run_task(domain=config["domain"], task=tasks[task_id],
                                      agent="llm_agent", user="user_simulator",
                                      llm_agent=provider.model, llm_user=provider.model,
                                      llm_args_agent=MODEL_ARGS.copy(), llm_args_user=MODEL_ARGS.copy(),
                                      max_steps=config["max_steps"], max_errors=config["max_errors"],
                                      evaluation_type=EvaluationType.ALL, seed=seed,
                                      enforce_communication_protocol=False)
                simulation.trial = 0
                write_json(path, simulation.model_dump(mode="json"))
                archive(run_dir, ids, budget, status="running")
    except BudgetStop:
        status = "budget_stopped"
    except BaseException:
        archive(run_dir, ids, budget, status="interrupted")
        raise
    return archive(run_dir, ids, budget, status=status)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", choices=("airline", "retail"), default="airline")
    parser.add_argument("--split", choices=("train",), default="train")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--mode", choices=("vanilla",), default="vanilla")
    parser.add_argument("--provider", choices=tuple(PROVIDERS), default="deepseek")
    parser.add_argument("--max-cost-rmb", type=Decimal, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-id", help="Resume with the same run ID and immutable configuration")
    parser.add_argument("--max-new-tasks", type=int, help="Run a smoke subset within the frozen pilot budget")
    args = parser.parse_args(argv)
    provider = PROVIDERS[args.provider]
    if not args.max_cost_rmb.is_finite() or args.max_cost_rmb <= 0:
        parser.error("--max-cost-rmb must be a finite positive amount")
    if args.max_new_tasks is not None and not 1 <= args.max_new_tasks <= args.limit:
        parser.error("--max-new-tasks must be between 1 and --limit")
    try:
        if args.max_cost_rmb.quantize(Decimal("0.000001")) != args.max_cost_rmb:
            parser.error("--max-cost-rmb supports up to six decimal places")
    except InvalidOperation:
        parser.error("Invalid monetary amount")
    run_id = args.run_id or f"m1_{args.domain}_{uuid4().hex[:12]}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", run_id):
        parser.error("Invalid run ID")
    if not args.dry_run and not os.environ.get(provider.key_env, "").strip():
        parser.error(f"Set {provider.key_env} in your environment before an online run")
    preflight()
    manifest = select_dev(args.domain, args.limit)
    config = {"run_id": run_id, "git_commit": git_commit(ROOT), "benchmark_commit": UPSTREAM_COMMIT,
              "domain": args.domain, "mode": args.mode, "split": args.split, "seed": 300,
              **provider.manifest(), "model_parameters": MODEL_ARGS, "evaluation_type": "ALL",
              "max_steps": 200, "max_errors": 10, "num_trials": 1, "max_concurrency": 1,
              "max_cost_rmb": str(args.max_cost_rmb.normalize())}
    from filelock import FileLock

    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(str(run_dir / ".run.lock"), timeout=0):
        for filename, expected in (("config.yaml", config), ("task_ids.json", manifest)):
            path = run_dir / filename
            if path.exists() and read_json(path) != expected:
                parser.error(f"Run configuration differs from existing {filename}")
            if not path.exists():
                # JSON is a YAML-compatible representation; no optional YAML dependency required.
                write_json(path, expected)
        (run_dir / "official").mkdir(exist_ok=True)
        budget = PilotBudget(run_dir / "budget.json", args.max_cost_rmb, MODEL_ARGS["max_tokens"], provider.name)
        if args.dry_run:
            previous = run_dir / "summary.json"
            if previous.exists():
                summary = read_json(previous)
                print(json.dumps({"run_id": run_id, "dry_run": True, **summary}, ensure_ascii=False, indent=2))
                return 0
            summary = archive(run_dir, manifest["task_ids"], budget, status="dry_run")
        else:
            start = time.perf_counter()
            summary = run_pilot(run_dir, config, manifest, budget, args.max_new_tasks)
            summary["session_elapsed_seconds"] = time.perf_counter() - start
            write_json(run_dir / "summary.json", summary)
        print(json.dumps({"run_id": run_id, **summary}, ensure_ascii=False, indent=2))
    return 0 if summary["status"] in ("complete", "partial", "dry_run") else 2


if __name__ == "__main__":
    raise SystemExit(main())
