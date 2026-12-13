"""E13: compare prompting, JSON Mode, and one repair on fixed synthetic tasks."""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson01_api import positive_int
from experiments.lesson02_context import append_request_record
from src.conversation import usage_totals
from src.llm_client import LLMClient
from src.schemas import RetailIntent
from src.structured_output import StructuredOutputPipeline

RESULTS = ROOT / "results"
PROMPT = """从用户文本提取电商意图。只输出一个 JSON 对象，不要输出 Markdown。
必须包含 operation、order_id、quantity、preserve_gifts 四个字段，不得添加其他字段。
operation 只允许 query_order、return_items、exchange_items、unknown。
order_id 是原文订单号字符串，未给出时写 null。quantity 是正整数，未明确时写 null。
preserve_gifts 是布尔值：明确保留赠品时为 true，明确不保留时为 false，未说明时写 null。
不确定操作时使用 unknown。不要推测订单号、数量或赠品要求。"""
FIELDS = tuple(RetailIntent.model_fields)

# Expected tuples are read only by the evaluator, never by the request builder.
CASES = (
    ("return-complete", "订单 RT-381 的 2 件商品我想退货，赠品我会留下。",
     ("return_items", "RT-381", 2, True)),
    ("lookup", "帮我查一下订单 LK-704 的配送进度。",
     ("query_order", "LK-704", None, None)),
    ("return-no-order", "我想退货，共三件，赠品也一起退，不保留。",
     ("return_items", None, 3, False)),
    ("exchange", "订单 EX-590 的一件上衣想换大一号，赠品不动，继续保留。",
     ("exchange_items", "EX-590", 1, True)),
    ("return-no-quantity", "订单 RT-204 想退货。",
     ("return_items", "RT-204", None, None)),
    ("exchange-missing", "我想换货，数量和订单号还要再确认。",
     ("exchange_items", None, None, None)),
    ("unknown-with-order", "订单 UK-623 让我有点犹豫，等我想好了再联系。",
     ("unknown", "UK-623", None, None)),
    ("unknown", "你好，我想先了解一下你们能提供什么服务。",
     ("unknown", None, None, None)),
)


def build_messages(request):
    return [{"role": "system", "content": PROMPT}, {"role": "user", "content": request}]


def evaluate(intent, expected):
    expected_fields = dict(zip(FIELDS, expected))
    actual = intent.model_dump() if intent is not None else {}
    matches = {field: field in actual and type(actual[field]) is type(expected_fields[field])
               and actual[field] == expected_fields[field] for field in FIELDS}
    return {"field_matches": matches, "task_success": all(matches.values())}


def run_e13(pipeline, *, model, max_tokens, run_id, save, request_source):
    attempts = {}
    paths = []

    def save_attempt(case_id, strategy, stage, result, json_mode, expected, initial_id=None):
        attempt_id = f"{run_id}:{case_id}:{strategy}:{stage}"
        values = asdict(result)
        values["intent"] = result.intent.model_dump() if result.intent is not None else None
        row = dict(
            values, record_type="attempt", run_id=run_id, experiment_id="E13", case_id=case_id,
            strategy=strategy, stage=stage, attempt_id=attempt_id, request_source=request_source,
            request_order=len(attempts) + 1, timestamp=datetime.now(timezone.utc).isoformat(),
            requested_model=model, initial_attempt_id=initial_id,
            shared_with=["C"] if strategy == "B" else [],
            request_parameters={"max_tokens": max_tokens, "json_mode": json_mode,
                                "stream": False, "thinking": {"type": "disabled"}, "sdk_max_retries": 0},
            evaluation=evaluate(result.intent, expected),
        )
        attempts[attempt_id] = row
        save(row)
        return attempt_id

    def save_path(case_id, strategy, initial_id, repair_id=None):
        final_id = repair_id or initial_id
        path_ids = [initial_id, repair_id] if repair_id else [initial_id]
        row = dict(
            record_type="path", request_source="offline", run_id=run_id, experiment_id="E13",
            case_id=case_id, strategy=strategy, initial_attempt_id=initial_id,
            repair_attempt_id=repair_id, final_attempt_id=final_id, attempt_ids=path_ids,
            reused_b_initial=strategy == "C", repair_triggered=repair_id is not None,
            final_status=attempts[final_id]["status"], evaluation=attempts[final_id]["evaluation"],
            path_seconds=sum(attempts[key]["processing_seconds"] for key in path_ids),
        )
        paths.append(row)
        save(row)

    for index, (case_id, request, expected) in enumerate(CASES):
        messages = build_messages(request)
        initial_ids = {}
        for strategy in (("A", "B") if index % 2 == 0 else ("B", "A")):
            json_mode = strategy == "B"
            initial = pipeline.attempt(messages, max_tokens=max_tokens, json_mode=json_mode)
            initial_ids[strategy] = save_attempt(case_id, strategy, "initial", initial, json_mode, expected)
            if strategy == "B":
                b_initial = initial

        repaired = pipeline.repair(messages, b_initial, max_tokens=max_tokens, json_mode=True)
        repair_id = (save_attempt(case_id, "C", "repair", repaired, True, expected, initial_ids["B"])
                     if repaired is not None else None)
        save_path(case_id, "A", initial_ids["A"])
        save_path(case_id, "B", initial_ids["B"])
        save_path(case_id, "C", initial_ids["B"], repair_id)
    return attempts, paths


def rate(count, denominator):
    return {"count": count, "denominator": denominator,
            "rate": count / denominator if denominator else None}


def summarize(attempts, paths):
    def consumption(rows):
        api_records = [
            {"usage": row["usage"], "elapsed_seconds": row["elapsed_seconds"],
             "status": "success" if row["api_success"] else "failed",
             "finish_reason": row["finish_reason"]}
            for row in rows
        ]
        return usage_totals(api_records)

    summary = {}
    for strategy in ("A", "B", "C"):
        group = [path for path in paths if path["strategy"] == strategy]
        final = [attempts[path["final_attempt_id"]] for path in group]
        logical_attempts = [attempts[key] for path in group for key in path["attempt_ids"]]
        planned = len(CASES)
        schema_valid = sum(row["schema_valid"] is True for row in final)
        repaired = [row for row, path in zip(final, group) if path["repair_triggered"]]
        summary[strategy] = {
            "planned_tasks": planned,
            "final_api_success": rate(sum(row["api_success"] for row in final), planned),
            "final_json_valid": rate(sum(row["json_valid"] is True for row in final), planned),
            "final_schema_valid": rate(schema_valid, planned),
            "field_accuracy": {
                field: rate(sum(row["evaluation"]["field_matches"][field] for row in final), planned)
                for field in FIELDS
            },
            "task_success": rate(sum(row["evaluation"]["task_success"] for row in final), planned),
            "semantic_error_given_schema_valid": rate(sum(
                row["schema_valid"] is True and not row["evaluation"]["task_success"] for row in final
            ), schema_valid),
            "repairs_triggered": len(repaired),
            "repair_schema_recovery": rate(sum(row["schema_valid"] is True for row in repaired), len(repaired)),
            "repair_task_recovery": rate(sum(row["evaluation"]["task_success"] for row in repaired), len(repaired)),
            "logical_path_consumption": consumption(logical_attempts),
            "path_seconds_total": sum(path["path_seconds"] for path in group) if group else None,
        }
    unique = list(attempts.values())
    real = [row for row in unique if row["request_source"] == "api"]
    return {
        "planned_tasks": len(CASES), "planned_api_requests_min": 2 * len(CASES),
        "planned_api_requests_max": 3 * len(CASES), "unique_attempts": len(unique),
        "unique_api_requests": len(real),
        "unique_api_success": rate(sum(row["api_success"] for row in real), len(real)),
        "unique_api_consumption": consumption(real), "strategies": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-tokens", type=positive_int, default=512)
    args = parser.parse_args()
    try:
        client = LLMClient(model=args.model)
    except ValueError as exc:
        parser.error(str(exc))

    def save(row):
        append_request_record(RESULTS / "lesson03_structured.jsonl", row,
                              request_source=row["request_source"])

    run_id = uuid4().hex
    attempts, paths = run_e13(StructuredOutputPipeline(client), model=args.model,
                              max_tokens=args.max_tokens, run_id=run_id, save=save, request_source="api")
    summary = dict(summarize(attempts, paths), run_id=run_id, experiment_id="E13",
                   requested_model=args.model, max_tokens=args.max_tokens, record_type="summary")
    append_request_record(RESULTS / "lesson03_structured_summary.jsonl", summary, request_source="offline")
    print(json.dumps(summary, indent=2))
    return int(any(not row["api_success"] for row in attempts.values()))


if __name__ == "__main__":
    sys.exit(main())
