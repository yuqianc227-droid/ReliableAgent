"""E05 measures observed API cache usage for four fixed prompt patterns."""

import argparse
import json
from pathlib import Path
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson01_api import positive_int
from experiments.lesson02_context import append_request_record
from src.context_manager import ContextConfig, ContextManager
from src.conversation import ConversationManager
from src.llm_client import LLMClient
from src.token_counter import TokenCounter

RESULTS_FILE = ROOT / "results" / "lesson02_cache.jsonl"
SYSTEM = "只执行用户消息最后一句的指令。"
TASK = "请仅输出 OK，不用解释。"


def cache_prompts():
    backgrounds = (
        "甲组仓储清单：普通纸箱、封箱带、标牌和防潮袋。 " * 90,
        "乙组配送台账：揽收时间、运输方式、交接位置和取件编号。 " * 90,
        "丙组客服手记：受理类别、联络方式、回访安排和通知时间。 " * 90,
    )
    return {
        "short_repeat": [f"短请求。{TASK}"] * 3,
        "long_repeat": [f"{backgrounds[0]}\n{TASK}"] * 3,
        "fixed_prefix": [f"{backgrounds[1]}\n备注 {marker}。{TASK}" for marker in ("A", "B", "C")],
        "fixed_suffix": [f"{marker}号样本。{backgrounds[2]}\n{TASK}" for marker in ("甲", "乙", "丙")],
    }


def run_cache(manager, prompts, run_id, save, *, clock=time.perf_counter):
    previous_start = None
    rows = []
    for group, inputs in prompts.items():
        for index, prompt in enumerate(inputs, 1):
            case = f"{group}-{index}"
            manager.create(case)
            started = clock()
            interval = None if previous_start is None else started - previous_start
            previous_start = started
            row = manager.send(case, prompt)
            output = row["output"]
            correct = None
            if row["status"] == "success":
                correct = row["finish_reason"] == "stop" and isinstance(output, str) and output.strip() == "OK"
            row.update(run_id=run_id, experiment_id="E05", case_id=case,
                       strategy=group, request_order=len(rows) + 1, repeat_index=index,
                       first_in_group=index == 1, start_interval_seconds=interval,
                       evaluation={"output_correct": correct})
            save(row)
            rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-tokens", type=positive_int, default=128)
    args = parser.parse_args()
    try:
        counter = TokenCounter(args.model)
        print(counter.info()["limitations"], file=sys.stderr)
        context = ContextManager(counter, config=ContextConfig(max_output_tokens=args.max_tokens))
        prompts = cache_prompts()
        if any(not context.build(SYSTEM, [], prompt)[1]["within_budget"]
               for inputs in prompts.values() for prompt in inputs):
            raise ValueError("缓存实验输入超出本地预算，请降低 --max-tokens 后重试。")
        manager = ConversationManager(LLMClient(model=args.model), SYSTEM, context)
    except ValueError as exc:
        parser.error(str(exc))

    def save(row):
        append_request_record(RESULTS_FILE, row, request_source="api" if row["api_called"] else "local")

    run_id = uuid4().hex
    rows = run_cache(manager, prompts, run_id, save)
    print(json.dumps({"run_id": run_id, "events": len(rows),
                      "api_calls": sum(row["api_called"] for row in rows),
                      "failed": sum(row["status"] == "failed" for row in rows)}))
    return int(any(row["status"] != "success" for row in rows))


if __name__ == "__main__":
    sys.exit(main())
