"""Local records and Chat Completions messages for native tool calls."""

from dataclasses import dataclass
import json
import os
import re
from typing import Any

NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class ToolCall:
    id: str | None
    name: str | None
    arguments: str | None
    type: str | None = "function"

    @classmethod
    def from_sdk(cls, call):
        function = getattr(call, "function", None)
        return cls(getattr(call, "id", None), getattr(function, "name", None),
                   getattr(function, "arguments", None), getattr(call, "type", None))

    def is_complete(self):
        return (self.type == "function" and isinstance(self.id, str)
                and ID_PATTERN.fullmatch(self.id) is not None
                and isinstance(self.name, str) and NAME_PATTERN.fullmatch(self.name) is not None
                and isinstance(self.arguments, str))


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str | None
    tool_name: str | None
    status: str
    handler_invoked: bool
    effect_state: str
    output: Any
    error: str | None
    elapsed_seconds: float
    validated_arguments: dict | None = None
    json_valid: bool | None = None
    schema_valid: bool | None = None


def validate_tool_batch(calls):
    if not calls or any(not isinstance(call, ToolCall) or not call.is_complete() for call in calls):
        raise ValueError("Tool call batch contains an incomplete or invalid call.")
    ids = [call.id for call in calls]
    if len(ids) != len(set(ids)):
        raise ValueError("Tool call batch contains duplicate IDs.")


def build_assistant_tool_message(content, calls):
    validate_tool_batch(calls)
    if content is not None and not isinstance(content, str):
        raise ValueError("Invalid assistant content.")
    return {"role": "assistant", "content": content, "tool_calls": [
        {"id": call.id, "type": "function",
         "function": {"name": call.name, "arguments": call.arguments}}
        for call in calls
    ]}


def build_tool_message(result):
    if not isinstance(result.tool_call_id, str) or ID_PATTERN.fullmatch(result.tool_call_id) is None:
        raise ValueError("Invalid tool result ID.")
    payload = {"status": result.status, "effect_state": result.effect_state,
               "handler_invoked": result.handler_invoked}
    if result.error is not None:
        payload["error"] = result.error
    if result.output is not None:
        payload["output"] = result.output
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        # Redact JSON values without changing protocol keys or escaping.
        def redact(value):
            if isinstance(value, str):
                return value.replace(key, "[REDACTED]")
            if isinstance(value, list):
                return [redact(item) for item in value]
            if isinstance(value, dict):
                return {name: redact(item) for name, item in value.items() if key not in name}
            return value
        payload = redact(payload)
    content = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    return {"role": "tool", "tool_call_id": result.tool_call_id, "content": content}


def build_tool_round(content, calls, results):
    assistant = build_assistant_tool_message(content, calls)
    if [call.id for call in calls] != [result.tool_call_id for result in results]:
        raise ValueError("Each assistant tool call needs one matching result in call order.")
    return [assistant, *(build_tool_message(result) for result in results)]
