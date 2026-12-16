"""E14 selection, E15 one tool round trip, and E16 offline fault injection."""

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson01_api import positive_int
from experiments.lesson02_context import append_request_record
from experiments.lesson04_faults import run_e16
from src.conversation import usage_totals
from src.llm_client import LLMClient, LLMRequestError
from src.mock_retail import MockRetail
from src.strict_json import strict_json_loads
from src.tool_execution import ToolExecutor, validate_arguments
from src.tool_protocol import build_tool_round

RESULTS = ROOT / "results"
TOOL_SYSTEM = "你在虚构客服环境中工作。用户给出完整参数时调用合适的工具，不猜测订单号。普通问候直接回复。"
ROUND_SYSTEM = (
    "你在虚构客服环境中工作。必须先用工具取得真实结果，等到工具返回后只输出一行。"
    "订单用 订单号|状态，状态沿用工具中的 delivered、pending 或错误码 order_not_found。"
    "金额用 TOTAL|整数分，直接采用工具的 total_cents。不要添加 Markdown 或解释。"
)
ORDER = "get_order_details"
PRODUCT = "get_product_details"
TOTAL = "calculate_total"

E14_CASES = (
    ("order", "请查询订单 ORD-101。", [(ORDER, {"order_id": "ORD-101"})], "tool"),
    ("product", "请查询商品 SKU-101。", [(PRODUCT, {"product_id": "SKU-101"})], "tool"),
    ("total", "商品单价 2599 分，买 3 件，帮我算总额。", [(TOTAL, {"unit_price_cents": 2599, "quantity": 3})], "tool"),
    ("multiple", "请查询 ORD-101 和 ORD-202 两个订单。", [(ORDER, {"order_id": "ORD-101"}),
                                                         (ORDER, {"order_id": "ORD-202"})], "tool"),
    ("greeting", "你好！", [], "greeting"),
    ("missing_id", "我想查订单，但我没给订单号。", [], "clarify"),
)
E15_CASES = (
    ("delivered", "请查询 ORD-101。", [(ORDER, {"order_id": "ORD-101"})], "ORD-101|delivered"),
    ("pending", "请查询 ORD-202。", [(ORDER, {"order_id": "ORD-202"})], "ORD-202|pending"),
    ("not_found", "请查询 ORD-999。", [(ORDER, {"order_id": "ORD-999"})], "ORD-999|order_not_found"),
    ("total", "请用工具计算单价 2599 分的商品买 3 件的总额。",
     [(TOTAL, {"unit_price_cents": 2599, "quantity": 3})], "TOTAL|7797"),
)


def check_selection(registry, response, expected, behavior="tool"):
    calls = response.get("tool_calls", [])
    complete = bool(response.get("assistant_tool_message"))
    checks = []
    validated = []
    for call in calls:
        check = validate_arguments(registry, call)
        args = check.model.model_dump(mode="json") if check.model is not None else None
        json_valid = check.json_valid
        if check.status == "unknown_tool":
            try:
                strict_json_loads(call.arguments)
            except (ValueError, RecursionError):
                json_valid = False
            else:
                json_valid = True
        checks.append({
            "tool_call_id": call.id, "tool_name": call.name, "status": check.status,
            "validated_arguments": args, "json_valid": json_valid is True,
            "schema_valid": check.schema_valid is True,
            "semantic_match": args is not None and (call.name, args) in expected,
        })
        if args is not None:
            validated.append((call.name, args))

    if behavior == "tool":
        selected = complete and Counter(call.name for call in calls) == Counter(name for name, _ in expected)
    else:
        text = response.get("content")
        pattern = r"你好|您好|\bhello\b|\bhi\b" if behavior == "greeting" else r"订单号|订单编号|下单编号"
        selected = (not calls and response.get("finish_reason") == "stop" and isinstance(text, str)
                    and re.search(pattern, text, re.IGNORECASE) is not None)
    def pair_counts(pairs):
        return Counter((name, json.dumps(args, sort_keys=True)) for name, args in pairs)

    semantic = selected and pair_counts(validated) == pair_counts(expected)
    return {"tool_selection_correct": selected, "parameter_semantics_correct": semantic if behavior == "tool" else None,
            "behavior_correct": semantic, "expected_behavior": behavior, "checks": checks}


def tool_evidence(result):
    """Return the answer supported by a checked actual tool result."""
    data = result.output
    if result.tool_name == ORDER and isinstance(data, dict):
        if result.status == "business_error" and data.get("code") == "order_not_found":
            return f"{data['order_id']}|order_not_found"
        if result.status == "success" and data.get("status") in {"delivered", "pending"}:
            return f"{data['order_id']}|{data['status']}"
    if result.tool_name == TOTAL and result.status == "success" and isinstance(data, dict):
        return f"TOTAL|{data['total_cents']}"
    return None


def run_online(experiment, client, *, model, max_tokens, run_id, save, request_source):
    if experiment not in ("E14", "E15"):
        raise ValueError("Expected E14 or E15.")
    registry = MockRetail().registry(include_mutating=False)
    schemas = registry.schemas()
    requests, cases = [], []

    def request(messages, case_id, stage, tool_choice):
        request_id = f"{run_id}:{case_id}:{stage}"
        timestamp = datetime.now(timezone.utc).isoformat()
        try:
            response = client.chat(messages, max_tokens=max_tokens, tools=schemas, tool_choice=tool_choice)
            status, error = "success", None
        except LLMRequestError as exc:
            response = {"elapsed_seconds": exc.elapsed_seconds}
            status, error = "failed", "API request failed."
        row = {
            "record_type": "request", "request_source": request_source, "run_id": run_id,
            "experiment_id": experiment, "case_id": case_id, "request_id": request_id,
            "timestamp": timestamp, "stage": stage, "status": status, "error": error,
            "requested_model": model, "response_model": response.get("model"),
            "response_id": response.get("response_id"), "content": response.get("content"),
            "tool_calls": [asdict(call) for call in response.get("tool_calls", [])],
            "assistant_tool_message": response.get("assistant_tool_message"),
            "tool_protocol_error": response.get("tool_protocol_error"),
            "finish_reason": response.get("finish_reason"), "usage": response.get("usage"),
            "elapsed_seconds": response.get("elapsed_seconds"), "messages": messages,
            "request_parameters": {"max_tokens": max_tokens, "stream": False,
                                   "thinking": {"type": "disabled"}, "tool_choice": tool_choice,
                                   "sdk_max_retries": 0, "tools": [x["function"]["name"] for x in schemas]},
        }
        requests.append(row)
        save(row)
        return response, request_id

    fixtures = E14_CASES if experiment == "E14" else E15_CASES
    for case_id, question, expected, target in fixtures:
        system = TOOL_SYSTEM if experiment == "E14" else ROUND_SYSTEM
        messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
        first, initial_id = request(messages, case_id, "initial", "auto")
        selection = check_selection(registry, first, expected, target if experiment == "E14" else "tool")
        tool_results, tool_messages = [], []
        final_answer = followup_id = evidence = None
        if experiment == "E15" and first.get("assistant_tool_message") and first.get("finish_reason") == "tool_calls":
            calls = first["tool_calls"]
            tool_results = ToolExecutor(registry).execute_batch(calls)
            round_messages = build_tool_round(first.get("content"), calls, tool_results)
            tool_messages = round_messages[1:]
            followup, followup_id = request([*messages, *round_messages], case_id, "followup", "none")
            final_answer = followup.get("content")
            if len(tool_results) == 1:
                evidence = tool_evidence(tool_results[0])
            passed = (selection["behavior_correct"] and evidence == target
                      and followup.get("finish_reason") == "stop" and not followup.get("tool_calls")
                      and isinstance(final_answer, str) and final_answer.strip() == evidence)
        else:
            passed = experiment == "E14" and selection["behavior_correct"]
        row = {
            "record_type": "case", "request_source": "offline", "run_id": run_id,
            "experiment_id": experiment, "case_id": case_id, "request_id": initial_id,
            "followup_request_id": followup_id, "expected_tools": expected, "selection": selection,
            "tool_results": [asdict(result) for result in tool_results], "tool_messages": tool_messages,
            "final_answer": final_answer, "evidence_answer": evidence,
            "expected_answer": target if experiment == "E15" else None, "passed": passed,
        }
        cases.append(row)
        save(row)
    return requests, cases


def rate(count, total):
    return {"count": count, "denominator": total, "rate": count / total if total else None}


def summarize_online(experiment, requests, cases):
    calls = [check for case in cases for check in case["selection"]["checks"]]
    stats = {
        "planned_cases": len(E14_CASES) if experiment == "E14" else len(E15_CASES),
        "logical_paths": len(cases), "model_attempts": len(requests),
        "actual_api_requests": sum(row["request_source"] == "api" for row in requests),
        "api_success": rate(sum(row["status"] == "success" for row in requests), len(requests)),
        "tool_calls_proposed": len(calls), "tool_calls_processed": sum(len(row["tool_results"]) for row in cases),
        "handlers_invoked": sum(result["handler_invoked"] for row in cases for result in row["tool_results"]),
        "selection_accuracy": rate(sum(row["selection"]["tool_selection_correct"] for row in cases), len(cases)),
        "parameter_json_rate": rate(sum(call["json_valid"] for call in calls), len(calls)),
        "parameter_schema_rate": rate(sum(call["schema_valid"] for call in calls), len(calls)),
        "parameter_semantic_rate": rate(sum(call["semantic_match"] for call in calls), len(calls)),
        "case_success": rate(sum(row["passed"] for row in cases), len(cases)),
    }
    api_rows = [row for row in requests if row["request_source"] == "api"]
    stats["actual_api_usage"] = usage_totals(api_rows)
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", required=True, choices=("E14", "E15", "E16"))
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-tokens", type=positive_int, default=512)
    args = parser.parse_args()
    run_id = uuid4().hex
    path = RESULTS / ("lesson04_faults.jsonl" if args.experiment == "E16" else "lesson04_tools.jsonl")

    def save(row):
        append_request_record(path, row, request_source=row["request_source"])

    if args.experiment == "E16":
        rows = run_e16()
        for row in rows:
            save(dict(row, record_type="case", run_id=run_id, experiment_id="E16",
                      request_source="offline", request_id=None, response_model=None,
                      usage=None, elapsed_seconds=None))
        summary = {"planned_cases": len(rows), "passed": sum(row["passed"] for row in rows),
                   "actual_api_requests": 0, "handler_invocations": sum(row["handler_invoked"] for row in rows)}
        failed = summary["passed"] != len(rows)
    else:
        try:
            client = LLMClient(model=args.model)
        except ValueError as exc:
            parser.error(str(exc))
        requests, cases = run_online(args.experiment, client, model=args.model, max_tokens=args.max_tokens,
                                    run_id=run_id, save=save, request_source="api")
        summary = summarize_online(args.experiment, requests, cases)
        failed = any(row["status"] == "failed" for row in requests)
    report = dict(summary, record_type="summary", request_source="offline",
                  run_id=run_id, experiment_id=args.experiment,
                  timestamp=datetime.now(timezone.utc).isoformat())
    append_request_record(RESULTS / "lesson04_tools_summary.jsonl", report, request_source="offline")
    print(json.dumps(report, indent=2))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
