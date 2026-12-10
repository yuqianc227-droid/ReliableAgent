"""Run one DeepSeek experiment and append its result to a JSONL file."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

# Allow running this file directly from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.llm_client import LLMClient, LLMRequestError


RESULTS_FILE = Path(__file__).resolve().parents[1] / "results" / "lesson01_api.jsonl"


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("必须是大于 0 的整数")
    return number


def main():
    parser = argparse.ArgumentParser(description="运行一次 DeepSeek API 实验")
    parser.add_argument("--user", default="我购买的耳机可以退货吗？", help="用户消息")
    parser.add_argument("--max-tokens", type=positive_int, default=256, help="最大输出 Token 数")
    parser.add_argument("--model", default="deepseek-flash", help="模型名称")
    args = parser.parse_args()
    messages = [
        {"role": "system", "content": "你是一名电商售后助手。"},
        {"role": "user", "content": args.user},
    ]
    # Missing configuration is not an API request and therefore is not logged.
    try:
        client = LLMClient(model=args.model)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "requested_model": args.model,
        "request_parameters": {"max_tokens": args.max_tokens, "stream": False,
                               "thinking": {"type": "disabled"}},
        "messages": messages,
    }
    try:
        result = client.chat(messages, max_tokens=args.max_tokens)
        print(json.dumps(result["raw_response"], ensure_ascii=False, indent=2))
        record.update({"status": "success", "model": result["model"],
                       "response_id": result["response_id"],
                       "finish_reason": result["finish_reason"],
                       "output": result["content"], "usage": result["usage"],
                       "elapsed_seconds": result["elapsed_seconds"]})
        exit_code = 0
    except LLMRequestError as exc:
        print(str(exc), file=sys.stderr)
        record.update({"status": "failed", "error": str(exc),
                       "elapsed_seconds": exc.elapsed_seconds})
        exit_code = 1

    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
    print("实验记录已追加至 {}".format(RESULTS_FILE))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
