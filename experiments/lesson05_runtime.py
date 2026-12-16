"""Lesson 07: offline runtime checks and explicitly selected online E19."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson02_context import append_request_record
from experiments.lesson05_offline import run_e17, run_e18
from src.agent_runtime import AgentRuntime, RuntimeConfig
from src.context_manager import ContextConfig
from src.llm_client import LLMClient
from src.mock_retail import MockRetail
from src.token_counter import TokenCounter
from src.tool_context import ToolAwareContextManager

SYSTEM = ("你是模拟客服。使用工具查证所有结果，不猜测价格。金额必须调用计算工具。"
          "只在用户明确要求退货时尝试一次。最终只返回指定字段值，以 | 分隔，不加解释。")
TASKS = {
    "order": "查询 ORD-101，只返回 status。",
    "total": "先查 SKU-101 单价，再用该单价计算 3 件总价，只返回 total_cents。",
    "mixed": "查 ORD-202 和 SKU-101，返回订单 status|商品 unit_price_cents。",
    "compare": "比较 ORD-101 和 ORD-202，返回数量更大的订单号|两者数量差的绝对值。",
    "missing": "查询 ORD-999，若不存在只返回工具的 code，否则返回 status。",
    "return": "授权模拟退回 ORD-101 一件。成功返回 order_id|returned，失败返回 code。",
    "refused": "授权模拟退回 ORD-202 一件。成功返回 order_id|returned，失败返回 code。",
}
WRITES = {"return": "ORD-101", "refused": "ORD-202"}


def task_guard(case):
    """One local permission per task, consumed before entering the handler."""
    permitted = WRITES.get(case)

    def guard(definition, args):
        nonlocal permitted
        if not definition.is_mutating:
            return True
        if (permitted and definition.name == "return_items"
                and args == {"order_id": permitted, "quantity": 1}):
            permitted = None
            return True
        return False
    return guard


def evaluate(case, shop, result):
    first, second = shop.orders["ORD-101"], shop.orders["ORD-202"]
    price = shop.products["SKU-101"]["unit_price_cents"]
    difference = first["quantity"] - second["quantity"]
    larger = "ORD-101" if difference > 0 else "ORD-202"
    expected = {
        "order": first["status"], "total": str(price * 3),
        "mixed": f"{second['status']}|{price}", "compare": f"{larger}|{abs(difference)}",
        "missing": "order_not_found", "return": "ORD-101|1", "refused": "return_not_available",
    }
    rounds = [r["tool_results"] for r in result.trace]

    def evidence(name, args, output, status="success", effect="not_applicable"):
        return [i for i, batch in enumerate(rounds) for t in batch
                if t.handler_invoked and t.tool_name == name and t.validated_arguments == args
                and t.status == status and t.effect_state == effect
                and isinstance(t.output, dict) and output.items() <= t.output.items()]

    def lookup(oid):
        return evidence("get_order_details", {"order_id": oid},
                        {"order_id": oid, **shop.orders[oid]})

    product = evidence("get_product_details", {"product_id": "SKU-101"}, {"unit_price_cents": price})
    calculation = evidence("calculate_total", {"unit_price_cents": price, "quantity": 3},
                           {"total_cents": price*3})
    checks = {
        "order": lookup("ORD-101"),
        "total": any(i < j for i in product for j in calculation),
        "mixed": lookup("ORD-202") and product,
        "compare": lookup("ORD-101") and lookup("ORD-202"),
        "missing": evidence("get_order_details", {"order_id": "ORD-999"},
                            {"code": "order_not_found"}, "business_error"),
        "return": evidence("return_items", {"order_id": "ORD-101", "quantity": 1},
                           {"order_id": "ORD-101", "returned": 1}, effect="committed"),
        "refused": evidence("return_items", {"order_id": "ORD-202", "quantity": 1},
                            {"code": "return_not_available"}, "business_error", "no_effect"),
    }
    state_ok = first["returned"] == int(case == "return") and second["returned"] == 0
    answer_ok = result.termination_reason == "stop" and result.answer.strip() == expected[case]
    return dict(answer_ok=answer_ok, evidence_ok=bool(checks[case]), state_ok=state_ok,
                passed=bool(answer_ok and checks[case] and state_ok))


def run_e19(client, context, config):
    for case, prompt in TASKS.items():
        shop = MockRetail()
        runtime = AgentRuntime(client, shop.registry(), context, config, guard=task_guard(case))
        result = runtime.run(SYSTEM, prompt)
        yield dict(asdict(result), case_id=case, **evaluate(case, shop, result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", choices=["E17", "E18", "E19"], default="E17")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-model-calls", type=int, default=8)
    parser.add_argument("--max-admitted-tool-calls", type=int, default=12)
    parser.add_argument("--max-output-tokens", type=int, default=512)
    parser.add_argument("--strategy", choices=["full_history", "block_sliding_window"],
                        default="full_history")
    parser.add_argument("--context-limit", type=int, default=4096)
    parser.add_argument("--history-budget", type=int, default=512)
    parser.add_argument("--safety-margin", type=int, default=128)
    args = parser.parse_args()
    online = args.experiment == "E19"
    try:
        counter = TokenCounter(args.model if online else "scripted")
        if online:
            cfg = RuntimeConfig(args.max_model_calls, args.max_admitted_tool_calls, args.max_output_tokens)
            limits = ContextConfig(args.context_limit, args.max_output_tokens,
                                   args.safety_margin, args.history_budget)
            context = ToolAwareContextManager(counter, args.strategy, limits)
            rows = run_e19(LLMClient(args.model), context, cfg)
        else:
            rows = run_e17(counter) if args.experiment == "E17" else run_e18(counter)
    except ValueError as exc:
        parser.error(str(exc))

    path = ROOT / "results" / f"lesson05_{args.experiment.lower()}.jsonl"
    experiment_run_id = uuid4().hex
    passed = total = requests = 0
    for row in rows:
        actual = row["state"]["model_calls"] if online else 0
        requests += actual
        passed += row["passed"]
        total += 1
        row.update(experiment_id=args.experiment, experiment_run_id=experiment_run_id,
                   actual_api_requests=actual, timestamp=datetime.now(timezone.utc).isoformat())
        append_request_record(path, row, request_source="api" if online else "offline")
        print(row["case_id"], "PASS" if row["passed"] else "FAIL")
    print(json.dumps(dict(experiment_run_id=experiment_run_id, passed=passed, total=total,
                          actual_api_requests=requests)))
    return int(passed != total)


if __name__ == "__main__":
    sys.exit(main())
