"""Run the fixed Lesson 02 experiments against DeepSeek when invoked directly."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson01_api import positive_int
from src.conversation import ConversationManager, usage_totals
from src.llm_client import LLMClient

RESULTS_FILE = ROOT / "results" / "lesson02_context.jsonl"
SYSTEM = "你是订单查询助手。记住本会话提供的订单号。查询时只输出订单号，未知时只输出 UNKNOWN。"
QUESTION = "我的订单号是什么？"


def order_message(order):
    return f"请记住我的订单号：{order}"


def contains_order(output, order):
    return bool(isinstance(output, str) and re.search(
        rf"(?<![A-Za-z0-9-]){re.escape(order)}(?![A-Za-z0-9-])", output
    ))


def append_request_record(path, record, *, request_source):
    """Append a request with the configured key removed from all text values."""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()

    def redact(value):
        if isinstance(value, str) and key:
            return value.replace(key, "[REDACTED]")
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, dict):
            return {name: redact(item) for name, item in value.items()}
        return value

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(redact({**record, "request_source": request_source}),
                              ensure_ascii=False) + "\n")


def run_experiment(client, experiment_id, max_tokens, record_request):
    """Run cases in fixed order and pass each request record to the given sink."""
    run_id = uuid4().hex
    manager = ConversationManager(client, SYSTEM)
    records = []

    def save(record, case_id, strategy, evaluation):
        row = dict(record, run_id=run_id, experiment_id=experiment_id,
                   case_id=case_id, strategy=strategy, evaluation=evaluation)
        records.append(row)
        row["run_cumulative_usage"] = usage_totals(records)
        row["session_cumulative_usage"] = manager.get_usage(row["session_id"])
        record_request(row)

    if experiment_id == "E06":
        for index, order in enumerate(("ORD-6147", "ORD-2873", "ORD-9502")):
            strategies = ("no_history", "full_history")
            if index % 2:
                strategies = strategies[::-1]
            for strategy in strategies:
                case = f"order-{index + 1}"
                session = f"{case}-{strategy}"
                history = [] if strategy == "no_history" else [
                    {"role": "user", "content": order_message(order)},
                    {"role": "assistant", "content": "已记住订单号。"},
                ]
                manager.create(session, history)
                row = manager.send(session, QUESTION, max_tokens)
                output = row["output"]
                recalled = contains_order(output, order)
                unknown = isinstance(output, str) and output.strip() == "UNKNOWN"
                expected = order if history else "UNKNOWN"
                save(row, case, strategy, {
                    "expected": expected, "order_recalled": recalled,
                    "unknown_refusal": unknown, "passed": row["context_committed"]
                    and (recalled if history else unknown),
                })
    elif experiment_id == "E07":
        trajectory = []
        for length in range(5):
            session = f"history-{length}"
            manager.create(session, trajectory)
            row = manager.send(session, QUESTION, max_tokens)
            save(row, session, "full_history", {"history_turns": length})
            trajectory.extend([
                {"role": "user", "content": order_message(f"ORD-{8600 + length}")},
                {"role": "assistant", "content": "已记住订单号。"},
            ])
    elif experiment_id == "E08":
        orders = {"alpha": "ORD-4216", "beta": "ORD-7835"}
        for session in orders:
            manager.create(session)
        steps = [("alpha", "seed"), ("beta", "seed"),
                 ("alpha", "recall"), ("beta", "recall")]
        for step, (session, phase) in enumerate(steps, 1):
            order = orders[session]
            other = orders["beta" if session == "alpha" else "alpha"]
            user_input = order_message(order) if phase == "seed" else QUESTION
            own_seed = next((row for row in records if row["session_id"] == session), None)
            expected_history = []
            if own_seed and own_seed["context_committed"]:
                expected_history = [
                    {"role": "user", "content": order_message(order)},
                    {"role": "assistant", "content": own_seed["output"]},
                ]
            row = manager.send(session, user_input, max_tokens)
            messages = row["messages"]
            isolated = messages == [
                {"role": "system", "content": SYSTEM},
                *expected_history,
                {"role": "user", "content": user_input},
            ] and not any(contains_order(msg["content"], other) for msg in messages)
            correct = contains_order(row["output"], order)
            other_recalled = contains_order(row["output"], other)
            save(row, f"{step}-{phase}", "full_history", {
                "messages_isolated": isolated, "expected_order": order,
                "correct_order_in_output": correct, "other_order_in_output": other_recalled,
                "own_history_present": bool(expected_history),
                "passed": isolated and row["context_committed"] and (
                    phase == "seed" or (bool(expected_history) and correct and not other_recalled)
                ),
            })
    else:
        raise ValueError(f"未知实验：{experiment_id}")
    return records


def main():
    parser = argparse.ArgumentParser(description="执行真实上下文实验")
    parser.add_argument("--experiment", required=True, choices=("E06", "E07", "E08"))
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-tokens", default=512, type=positive_int)
    args = parser.parse_args()
    try:
        client = LLMClient(model=args.model)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1

    def save(row):
        append_request_record(RESULTS_FILE, row, request_source="api")
        print(row["case_id"], row["strategy"], row["status"], row["evaluation"])

    records = run_experiment(client, args.experiment, args.max_tokens, save)
    print(f"run_id={records[0]['run_id']}，已记录 {len(records)} 次请求：{RESULTS_FILE}")
    return int(any(row["status"] == "failed" for row in records))


if __name__ == "__main__":
    sys.exit(main())
