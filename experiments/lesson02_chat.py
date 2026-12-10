"""Interactive Lesson 02 chat with independent in-memory sessions."""

import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.lesson01_api import positive_int
from experiments.lesson02_context import append_request_record
from src.conversation import ConversationManager
from src.llm_client import LLMClient

RESULTS_FILE = ROOT / "results" / "lesson02_chat.jsonl"


def main():
    parser = argparse.ArgumentParser(description="运行多会话对话")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-tokens", type=positive_int, default=512)
    args = parser.parse_args()
    try:
        client = LLMClient(model=args.model)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1

    manager = ConversationManager(client, "你是一名电商售后助手。")
    session_id = "default"
    session_ids = {session_id}
    manager.create(session_id)
    run_id = uuid4().hex
    request_number = 0
    print("命令：/switch SESSION_ID 切换或创建，/usage 查看用量，/clear 清空，/exit 退出")
    while True:
        try:
            message = input(f"[{session_id}] 你：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not message:
            continue
        command, *arguments = message.split(maxsplit=1)
        if command == "/exit":
            return 0
        if command == "/switch":
            if len(arguments) != 1:
                print("用法：/switch SESSION_ID")
                continue
            session_id = arguments[0]
            if session_id not in session_ids:
                manager.create(session_id)
                session_ids.add(session_id)
        elif command == "/usage":
            print(json.dumps(manager.get_usage(session_id), indent=2))
        elif command == "/clear":
            manager.clear(session_id)
            print("已清空本会话历史和用量。")
        elif command.startswith("/"):
            print("未知命令。")
        else:
            request_number += 1
            row = manager.send(session_id, message, args.max_tokens)
            append_request_record(RESULTS_FILE, dict(
                row, run_id=run_id, experiment_id="CHAT", case_id=str(request_number),
                strategy="full_history", evaluation=None,
                session_cumulative_usage=manager.get_usage(session_id),
            ), request_source="api")
            if row["error"]:
                print(row["error"]["message"], file=sys.stderr)
            else:
                if row["output"]:
                    print("助手：" + row["output"])
                if row["finish_reason"] == "length":
                    print("输出已截断，本轮未写入历史。")
                elif not row["context_committed"]:
                    print("响应为空或未正常结束，本轮未写入历史。")


if __name__ == "__main__":
    sys.exit(main())
