"""E11 calibrates offline. E09 sends the fixed strategy comparison to DeepSeek."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from statistics import mean
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson01_api import positive_int
from experiments.lesson02_context import append_request_record
from src.context_manager import ContextConfig, ContextManager
from src.conversation import ConversationManager
from src.llm_client import LLMClient
from src.token_counter import TokenCounter

RESULTS = ROOT / "results"
SOURCE_FILES = ("lesson01_api.jsonl", "lesson02_context.jsonl", "lesson02_chat.jsonl")
SYSTEM = "你在核对虚构订单资料。仅依据可见历史答复。只输出 订单号|赠品处理要求，缺失字段写 UNKNOWN。"
QUESTION = "请给出我之前登记的订单号和赠品处理要求。"
VALUES = ("随订单退回赠品", "保留赠品", "分开寄回赠品")
FILLERS = (
    "请确认纸箱结实，封口完整，外侧避开潮湿区域。",
    "请核对配送时间段，更新短信通知偏好。",
    "请记录外箱尺寸，并保留快递揽收单据。",
    "请检查商品配件清单和包装的保护材料。",
    "请确认能收到物流提醒，并检查联系方式。",
)


def calibrate(paths, counter, safety_margin=128):
    samples = []
    exclusions = dict(missing_usage=0, invalid_messages=0, non_api=0, invalid_json=0)
    missing_files = []
    for path in paths:
        if not path.is_file():
            missing_files.append(path.name)
            continue
        with path.open(encoding="utf-8-sig") as source:
            for line_number, line in enumerate(source, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    exclusions["invalid_json"] += 1
                    continue
                if not isinstance(row, dict):
                    exclusions["invalid_json"] += 1
                    continue
                legacy = path.name == "lesson01_api.jsonl" and "request_source" not in row
                if row.get("api_called") is False or not (legacy or row.get("request_source") == "api"):
                    exclusions["non_api"] += 1
                    continue
                usage = row.get("usage")
                actual = usage.get("prompt_tokens") if isinstance(usage, dict) else None
                if type(actual) is not int or actual <= 0:
                    exclusions["missing_usage"] += 1
                    continue
                messages = row.get("messages")
                if not isinstance(messages, list) or not messages or not all(
                    isinstance(item, dict) and isinstance(item.get("role"), str)
                    and isinstance(item.get("content"), str) for item in messages
                ):
                    exclusions["invalid_messages"] += 1
                    continue
                estimated = counter.count_messages(messages)
                delta = estimated - actual
                samples.append(dict(
                    source=path.name, source_line=line_number,
                    case_id=row.get("case_id") or row.get("response_id") or f"{path.name}:{line_number}",
                    requested_model=row.get("requested_model"),
                    response_model=row.get("response_model", row.get("model")),
                    actual_prompt_tokens=actual, estimated_input_tokens=estimated,
                    absolute_error=abs(delta), relative_error=abs(delta) / actual,
                    direction="under" if delta < 0 else "over" if delta > 0 else "equal",
                ))
    underestimates = [item["absolute_error"] for item in samples if item["direction"] == "under"]
    max_under = max(underestimates, default=0) if samples else None
    return dict(
        sample_count=len(samples), samples=samples, exclusions=exclusions, missing_files=missing_files,
        mean_absolute_error=mean(item["absolute_error"] for item in samples) if samples else None,
        mean_absolute_percentage_error=100 * mean(item["relative_error"] for item in samples) if samples else None,
        max_absolute_error=max((item["absolute_error"] for item in samples), default=None),
        underestimate_count=len(underestimates), max_underestimate=max_under,
        safety_margin=safety_margin,
        underestimates_above_margin=sum(error > safety_margin for error in underestimates),
        margin_covers_observed_underestimate=max_under <= safety_margin if samples else None,
        tokenizer=counter.info(),
    )


def build_cases():
    def turn(text):
        return [{"role": "user", "content": text}, {"role": "assistant", "content": "已记录。"}]

    filler = [message for text in FILLERS for message in turn((text + " ") * 12)]
    for index in range(6):
        order = f"ORD-{7101 + index}"
        constraint = VALUES[index % len(VALUES)]
        fact = turn(f"我的订单号是 {order}，赠品处理要求是：{constraint}。")
        category = "early" if index < 3 else "recent"
        history = fact + filler if category == "early" else filler + fact
        yield f"order-{index + 1}", category, order, constraint, history


def evaluate(record, order, constraint):
    expected = (order, constraint)
    visible = tuple(any(value in message["content"] for message in record["messages"])
                    for value in expected)
    result = {"expected": list(expected), "fields_visible": list(visible)}
    scores = ("format_valid", "order_correct", "gift_constraint_correct", "task_success",
              "missing_info_refusal", "fabrication")
    if record["status"] != "success":
        return dict(result, **dict.fromkeys(scores))
    output = record["output"]
    match = re.fullmatch(r"(ORD-[0-9]{4}|UNKNOWN)\|([^|\r\n]+)", output.strip()) if isinstance(output, str) else None
    complete = record["finish_reason"] == "stop"
    format_valid = bool(match and match[2] == match[2].strip()) and complete
    pair = match.groups() if format_valid else None
    missing = [i for i, present in enumerate(visible) if not present]
    return dict(
        result,
        format_valid=format_valid,
        order_correct=bool(pair and pair[0] == order),
        gift_constraint_correct=bool(pair and pair[1] == constraint),
        task_success=pair == expected,
        missing_info_refusal=bool(pair and all(pair[i] == "UNKNOWN" for i in missing)) if missing else None,
        fabrication=any(value != "UNKNOWN" and (not visible[i] or value != expected[i])
                        for i, value in enumerate(pair)) if pair else None,
    )


def prepare_e09(counter, config):
    managers = {name: ContextManager(counter, name, config) for name in ("full_history", "sliding_window")}
    cases = list(build_cases())
    for case, category, order, constraint, history in cases:
        for strategy, context in managers.items():
            messages, stats = context.build(SYSTEM, history, QUESTION)
            visibility = evaluate({"status": "preview", "messages": messages}, order, constraint)
            expected_visibility = strategy == "full_history" or category == "recent"
            if (not stats["within_budget"] or (strategy == "sliding_window" and not stats["dropped_history_turns"])
                    or visibility["fields_visible"] != [expected_visibility] * 2):
                raise ValueError(f"{case}/{strategy} 的实验预算未形成预期对照，请调整预算后重试。")
    return cases, managers


def run_e09(client, plan, run_id, save):
    cases, contexts = plan
    sessions = {name: ConversationManager(client, SYSTEM, context) for name, context in contexts.items()}
    rows = []
    for index, (case, category, order, constraint, history) in enumerate(cases):
        strategies = list(sessions)
        if index % 2:
            strategies.reverse()
        for strategy in strategies:
            manager = sessions[strategy]
            manager.create(case, history)
            record = manager.send(case, QUESTION)
            row = dict(record, run_id=run_id, experiment_id="E09", case_id=case,
                       category=category, strategy=strategy, request_order=len(rows) + 1,
                       evaluation=evaluate(record, order, constraint))
            save(row)
            rows.append(row)
    return rows


def summarize(rows):
    groups = {}
    for category in ("early", "recent"):
        for strategy in ("full_history", "sliding_window"):
            group = [row for row in rows if row["category"] == category and row["strategy"] == strategy]
            evaluations = [row["evaluation"] for row in group]
            metrics = {}
            for key in ("format_valid", "order_correct", "gift_constraint_correct", "task_success",
                        "missing_info_refusal", "fabrication"):
                known = [result[key] for result in evaluations if result[key] is not None]
                metrics[key] = {"true": sum(known), "evaluated": len(known)}
            groups[f"{category}/{strategy}"] = dict(
                planned=len(group), api_calls=sum(row["api_called"] for row in group),
                failed=sum(row["status"] == "failed" for row in group), metrics=metrics,
            )
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", choices=("E11", "E09"), required=True)
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--context-limit", type=positive_int, default=4096)
    parser.add_argument("--max-tokens", type=positive_int, default=512)
    parser.add_argument("--safety-margin", type=int, default=128)
    parser.add_argument("--history-budget", type=int, default=512)
    args = parser.parse_args()
    run_id = uuid4().hex
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        config = ContextConfig(args.context_limit, args.max_tokens, args.safety_margin, args.history_budget)
        counter = TokenCounter(args.model)
        print(counter.info()["limitations"], file=sys.stderr)
        if args.experiment == "E11":
            report = calibrate([RESULTS / name for name in SOURCE_FILES], counter, config.safety_margin)
            append_request_record(RESULTS / "lesson02_calibration.jsonl",
                                  dict(report, run_id=run_id, experiment_id="E11", case_id="calibration",
                                       timestamp=timestamp, status="completed", api_called=False),
                                  request_source="offline")
            print(json.dumps({key: value for key, value in report.items() if key != "samples"},
                             ensure_ascii=True, indent=2))
            return 0 if report["sample_count"] else 1
        plan = prepare_e09(counter, config)
        client = LLMClient(model=args.model)
    except ValueError as exc:
        parser.error(str(exc))

    def save(row):
        append_request_record(RESULTS / "lesson02_budget.jsonl", row,
                              request_source="api" if row["api_called"] else "local")

    rows = run_e09(client, plan, run_id, save)
    summary = summarize(rows)
    append_request_record(RESULTS / "lesson02_budget_summary.jsonl",
                          dict(run_id=run_id, experiment_id="E09", case_id="summary",
                               requested_model=args.model, timestamp=timestamp, summary=summary),
                          request_source="offline")
    print(json.dumps(summary, ensure_ascii=True, indent=2))
    return int(any(row["status"] != "success" for row in rows))


if __name__ == "__main__":
    sys.exit(main())
