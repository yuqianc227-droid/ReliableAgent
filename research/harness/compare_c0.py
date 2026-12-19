"""Run the fixed 10-task MockRetail Dev smoke in vanilla and zero-interference C0 modes."""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import time

from openai import OpenAI

from research.adapters.pilot_budget import PilotBudget
from research.adapters.provider_config import PROVIDERS
from research.harness.gated_wrapper import GatedAgent
from src.agent_runtime import AgentRuntime, RuntimeConfig
from src.context_manager import ContextConfig
from src.llm_client import LLMClient
from src.mock_retail import MockRetail
from src.token_counter import TokenCounter
from src.tool_context import ToolAwareContextManager


DEV_TASKS = (
    ("order_101", "Find the status and remaining returnable quantity of order ORD-101."),
    ("order_202", "Find the status of order ORD-202."),
    ("product_101", "Find the name and unit price in cents of product SKU-101."),
    ("total_1", "Calculate the total for 2599 cents per item and quantity 2."),
    ("total_2", "Calculate 1250 cents times quantity 4."),
    ("order_101_qty", "How many items were in order ORD-101?"),
    ("product_missing", "Look up product SKU-999."),
    ("order_missing", "Look up order ORD-999."),
    ("total_3", "Calculate 999 cents times quantity 3."),
    ("order_202_qty", "How many items are in order ORD-202?"),
)
PROMPT_TOKEN_CAP = 4096
MAX_OUTPUT_TOKENS = 128


class BudgetedCompletion:
    """OpenAI-compatible completion boundary with worst-case pre-reservation."""

    def __init__(self, provider_name, budget):
        provider = PROVIDERS[provider_name]
        key = os.environ.get(provider.key_env, "").strip()
        if not key:
            raise ValueError(f"Missing credential: {provider.key_env}")
        self.provider = provider
        self.budget = budget
        self.client = OpenAI(api_key=key, base_url=provider.base_url, max_retries=0)

    def create(self, **kwargs):
        kwargs["model"] = self.provider.model
        kwargs["num_retries"] = 0
        call = self.budget.reserve(kwargs)
        call["prompt_token_cap"] = PROMPT_TOKEN_CAP
        self.budget.persist()
        kwargs.pop("num_retries", None)
        kwargs.pop("base_url", None)
        kwargs.pop("api_key", None)
        kwargs.pop("allowed_openai_params", None)
        kwargs.pop("max_retries", None)
        kwargs["model"] = self.provider.model_id
        try:
            response = self.client.chat.completions.create(**kwargs)
            self.budget.settle(call, response)
            return response
        except BaseException as exc:
            call["error_type"] = type(exc).__name__
            self.budget.unknown(call)
            raise


class _CompletionNamespace:
    def __init__(self, completion):
        self.completions = completion


class _ChatNamespace:
    def __init__(self, completion):
        self.chat = _CompletionNamespace(completion)


class RuntimeClient:
    def __init__(self, model, completion):
        self.model = model
        self.client = _ChatNamespace(completion)

    def chat(self, *args, **kwargs):
        return LLMClient.chat(self, *args, **kwargs)


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=asdict), encoding="utf-8")
    temp.replace(path)


def _append_jsonl(path, row):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=asdict) + "\n")


def _write_jsonl(path, rows):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=asdict) + "\n")
    temp.replace(path)


def _runtime(client, shop):
    counter = TokenCounter()
    context = ToolAwareContextManager(
        counter, config=ContextConfig(context_limit=PROMPT_TOKEN_CAP,
                                      max_output_tokens=MAX_OUTPUT_TOKENS,
                                      safety_margin=384, history_budget=1024))
    return AgentRuntime(client, shop.registry(), context,
                       RuntimeConfig(max_model_calls=6, max_admitted_tool_calls=8,
                                     max_output_tokens=MAX_OUTPUT_TOKENS))


class SmokeBudget(PilotBudget):
    """Reserve against the runner's enforced prompt ceiling, not model max context."""

    def __init__(self, path, max_cost, provider):
        super().__init__(path, max_cost, MAX_OUTPUT_TOKENS, provider=provider)
        if any(call.get("prompt_token_cap") != PROMPT_TOKEN_CAP for call in self.calls):
            raise ValueError("Budget ledger was created with a different prompt token cap")
        self.pricing = {**self.pricing, "max_context_tokens": PROMPT_TOKEN_CAP}
        self.reservation = self.cost(PROMPT_TOKEN_CAP, MAX_OUTPUT_TOKENS, self.pricing)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--provider", choices=tuple(PROVIDERS), default="gpuhome")
    parser.add_argument("--max-cost-rmb", type=float, required=True)
    parser.add_argument("--mode", choices=("vanilla", "gated_off", "both"), default="both")
    parser.add_argument("--limit", type=int, choices=range(1, len(DEV_TASKS) + 1), default=len(DEV_TASKS))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.max_cost_rmb <= 0:
        parser.error("--max-cost-rmb must be positive")

    root = Path("experiments/v2") / args.run_id
    if root.exists() and not root.is_dir():
        parser.error("run path exists and is not a directory")
    modes = ("vanilla", "gated_off") if args.mode == "both" else (args.mode,)
    tasks = DEV_TASKS[:args.limit]
    task_ids = [task_id for task_id, _ in tasks]
    manifest = {"run_id": args.run_id, "provider": args.provider,
                "model": PROVIDERS[args.provider].model,
                "modes": modes, "dev_task_ids": task_ids, "held_out_task_ids": [],
                "max_cost_rmb": args.max_cost_rmb,
                "prompt_token_cap": PROMPT_TOKEN_CAP,
                "max_output_tokens": MAX_OUTPUT_TOKENS,
                "tools_sort_keys": True, "candidate_trace": "candidate_trace.jsonl",
                "executed_trajectory": "executed_trajectory.jsonl",
                "dry_run": args.dry_run}
    if args.dry_run:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0

    root.mkdir(parents=True, exist_ok=True)
    _write_json(root / "config.json", manifest)
    _write_json(root / "task_ids.json", {"dev": task_ids, "held_out": []})
    budget = SmokeBudget(root / "request_budget.json", args.max_cost_rmb, args.provider)
    completion = BudgetedCompletion(args.provider, budget)
    client = RuntimeClient(PROVIDERS[args.provider].model, completion)
    start = time.perf_counter()
    candidate_path = root / "candidate_trace.jsonl"
    executed_path = root / "executed_trajectory.jsonl"
    for mode in modes:
        mode_dir = root / mode
        mode_dir.mkdir(parents=True, exist_ok=True)
        done = {row["task_id"] for row in map(json.loads, (mode_dir / "results.jsonl").read_text(
            encoding="utf-8").splitlines())} if (mode_dir / "results.jsonl").exists() else set()
        for task_id, prompt in tasks:
            if task_id in done:
                continue
            shop = MockRetail()
            runtime = _runtime(client, shop)
            if mode == "vanilla":
                result = runtime.run("You are a careful retail support agent. Use tools when needed.", prompt)
            else:
                result = GatedAgent(runtime, c0=True, candidate_path=candidate_path,
                                    executed_path=executed_path).run(
                    "You are a careful retail support agent. Use tools when needed.", prompt)
            row = {"task_id": task_id, "mode": mode, "termination_reason": result.termination_reason,
                   "answer": result.answer, "state": asdict(result.state), "usage": result.usage,
                   "trace": result.trace}
            _append_jsonl(mode_dir / "results.jsonl", row)
            if result.termination_reason == "api_error":
                raise RuntimeError(f"API error for {task_id}; stopped to avoid repeated failed requests")

    executed = []
    for mode in modes:
        result_path = root / mode / "results.jsonl"
        for row in map(json.loads, result_path.read_text(encoding="utf-8").splitlines()):
            for trace in row["trace"]:
                invoked = [r for r in trace.get("tool_results", []) if r.get("handler_invoked")]
                if invoked:
                    ids = {r["tool_call_id"] for r in invoked}
                    executed.append({"task_id": row["task_id"], "mode": mode, **trace,
                                     "tool_calls": [c for c in trace.get("tool_calls", [])
                                                    if c.get("id") in ids],
                                     "tool_results": invoked})
    _write_jsonl(root / "executed_trajectory.jsonl", executed)
    (root / "candidate_trace.jsonl").touch(exist_ok=True)

    summary = {"elapsed_seconds": time.perf_counter() - start,
               "budget": budget.summary(), "completed_by_mode": {}}
    for mode in modes:
        file = root / mode / "results.jsonl"
        summary["completed_by_mode"][mode] = len(file.read_text(encoding="utf-8").splitlines()) if file.exists() else 0
    _write_json(root / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
