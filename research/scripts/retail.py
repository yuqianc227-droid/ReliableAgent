"""Fixed Retail splits, offline E20 and explicit official E21/E22 runs."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from uuid import uuid4

from provider_probe import probe

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / "third_party" / "tau2-bench-verified"
DATA = UPSTREAM / "data"
RETAIL = DATA / "tau2" / "domains" / "retail"
CONFIG = ROOT / "research" / "configs"
RESULTS = ROOT / "results" / "benchmark"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def split_manifest():
    path = RETAIL / "split_tasks.json"
    official = read_json(path)
    assert {key: len(ids) for key, ids in official.items()} == {
        "train": 74, "test": 40, "base": 114}
    train, test, base = (set(official[key]) for key in ("train", "test", "base"))
    assert (len(train), len(test), len(base)) == (74, 40, 114)
    assert train.isdisjoint(test) and train | test == base
    shuffled = sorted(train)
    random.Random(42).shuffle(shuffled)
    repair, gate = shuffled[:50], shuffled[50:]
    assert set(repair).isdisjoint(gate) and set(repair + gate) == train
    # Classify only train tasks by their set of expected action names.
    distributions = {key: Counter() for key in ("train", "repair", "gate")}
    seen = set()
    for task in read_json(RETAIL / "tasks.json"):
        task_id = task["id"]
        if task_id not in train:
            continue
        assert task_id not in seen
        seen.add(task_id)
        actions = (task.get("evaluation_criteria") or {}).get("actions") or []
        label = "+".join(sorted({a["name"] for a in actions})) or "(no actions)"
        distributions["train"][label] += 1
        distributions["repair" if task_id in repair else "gate"][label] += 1
    assert seen == train
    return {"seed": 42, "source_sha256": sha256(path.read_bytes()).hexdigest(),
            "repair": repair, "gate": gate, "smoke": repair[:5],
            "train_action_distribution": distributions}


def preflight(config):
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=UPSTREAM, text=True).strip()
    assert head == config["benchmark_commit"]
    assert not subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=UPSTREAM, text=True)
    assert config["domain"] == config["task_set_name"] == "retail"
    assert config["task_split_name"] == "train"
    assert config["agent"] == "llm_agent" and config["user"] == "user_simulator"
    assert config["evaluation_type"] == "ALL"
    assert config["llm_cache"] is config["enforce_communication_protocol"] is False
    os.environ["TAU2_DATA_DIR"] = str(DATA)


def official_config(config, ids, target):
    from tau2.config import LLM_CACHE_ENABLED
    from tau2.data_model.simulation import RunConfig

    assert LLM_CACHE_ENABLED is False
    keys = ("domain", "task_set_name", "task_split_name", "agent", "user",
            "max_steps", "max_errors", "num_trials", "seed", "max_concurrency",
            "enforce_communication_protocol")
    return RunConfig(**{key: config[key] for key in keys}, task_ids=ids,
                     llm_agent=config["model"], llm_user=config["model"],
                     llm_args_agent=config["model_parameters"],
                     llm_args_user=config["model_parameters"], save_to=str(target))


def write_summary(results, config, run_id, path):
    def usage(messages, field):
        values = [(m.get("usage") or {}).get(field) for m in messages]
        available = [v for v in values if v is not None]
        return {"known_sum": sum(available) if available else None,
                "unknown_messages": len(values) - len(available)}

    def estimated_cost(messages):
        values = [m.get("cost") for m in messages]
        return sum(values) if values and all(v is not None and v > 0 for v in values) else None

    with path.open("x", encoding="utf-8") as out:
        for sim in results.model_dump(mode="json")["simulations"]:
            msgs = sim["messages"]
            agent = [m for m in msgs if m["role"] == "assistant"]
            user = [m for m in msgs if m["role"] == "user"]
            # Official generate attaches raw_data to successful generations.
            agent_calls = [m for m in agent if m.get("raw_data") is not None]
            user_calls = [m for m in user if m.get("raw_data") is not None]
            calls = agent_calls + user_calls
            evaluation = sim.get("reward_info") or {}
            row = {key: sim[key] for key in ("id", "task_id", "trial", "seed",
                   "timestamp", "termination_reason", "duration")}
            row.update({key: evaluation.get(key) for key in
                        ("reward", "reward_basis", "reward_breakdown")})
            row.update(benchmark_commit=config["benchmark_commit"], run_id=run_id,
                       agent_model=config["model"], user_model=config["model"],
                       model_parameters=config["model_parameters"],
                       agent_model_calls=len(agent_calls), user_model_calls=len(user_calls),
                       call_count_basis="successful generations retained in trajectory",
                       tool_calls=sum(len(m.get("tool_calls") or []) for m in agent + user),
                       prompt_tokens=usage(calls, "prompt_tokens"),
                       completion_tokens=usage(calls, "completion_tokens"),
                       cache_hit_tokens=None, cache_miss_tokens=None,
                       agent_cost=estimated_cost(agent_calls), user_cost=estimated_cost(user_calls),
                       cost_basis="LiteLLM estimate from retained generations; zero or missing is unknown")
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", choices=["E20", "E21", "E22"], default="E20")
    parser.add_argument("--run", action="store_true", help="Explicitly run the paid benchmark")
    args = parser.parse_args()
    if args.run and args.experiment == "E20":
        parser.error("E20 is offline only")
    config = read_json(CONFIG / "retail.json")
    preflight(config)
    manifest = split_manifest()
    path = CONFIG / "retail_splits.json"
    assert read_json(path) == manifest, "Pinned split manifest differs"
    if args.experiment == "E20":
        from tau2.registry import registry
        from tau2.evaluator.evaluator import EvaluationType

        env = registry.get_env_constructor("retail")()
        registry.get_agent_constructor("llm_agent")
        registry.get_user_constructor("user_simulator")
        assert env.get_policy().strip()
        tools = env.get_tools()
        assert tools and EvaluationType.ALL
        checked = probe(config["model"], config["model_parameters"], tools)
        for key in ("smoke", "repair"):
            official_config(config, manifest[key], "dry_run")
        print(json.dumps({"split_sha256": sha256(path.read_bytes()).hexdigest(),
                          "tool_count": len(tools), "policy_chars": len(env.get_policy()),
                          "provider_probe": checked}, indent=2))
        return

    ids = manifest["smoke" if args.experiment == "E21" else "repair"]
    run_id = f"{args.experiment.lower()}_{uuid4().hex}"
    target = RESULTS / run_id
    run_config = official_config(config, ids, target)
    if not args.run:
        print(run_config.model_dump_json(indent=2))
        return
    if not os.getenv("DEEPSEEK_API_KEY", "").strip():
        parser.error("Set DEEPSEEK_API_KEY before running")
    from tau2.run import run_domain

    # Upstream records git rev-parse against the current working directory.
    os.chdir(UPSTREAM)
    results = run_domain(run_config)
    write_summary(results, config, run_id, target.with_suffix(".summary.jsonl"))


if __name__ == "__main__":
    main()
