"""Lesson 01: a small client for DeepSeek's Chat Completions API."""

import os
import time

from openai import OpenAI

from src.tool_protocol import ToolCall, build_assistant_tool_message


class LLMRequestError(Exception):
    """A failed API request, including its elapsed time in seconds."""

    def __init__(self, message, elapsed_seconds):
        super().__init__(message)
        self.elapsed_seconds = elapsed_seconds


class LLMClient:
    def __init__(self, model="deepseek-flash", timeout=60.0):
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise ValueError("缺少 DEEPSEEK_API_KEY 环境变量，请先配置密钥。")
        self.model = model
        self._api_key = api_key
        self.client = OpenAI(
            api_key=api_key,
            base_url="https://api.deepseek.com",
            timeout=timeout,
            max_retries=0,
        )

    def chat(self, messages, max_tokens=256, *, json_mode=False, tools=None, tool_choice=None):
        """Send messages and return the answer, metadata, usage and raw response."""
        if json_mode and (tools is not None or tool_choice is not None):
            raise ValueError("JSON Mode and tool calling use separate request paths.")
        if tool_choice is not None and not tools:
            raise ValueError("tool_choice requires a non-empty tools list.")
        options = {"response_format": {"type": "json_object"}} if json_mode else {}
        if tools is not None:
            options["tools"] = tools
        if tool_choice is not None:
            options["tool_choice"] = tool_choice
        start = time.perf_counter()
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                stream=False,
                extra_body={"thinking": {"type": "disabled"}},
                **options,
            )
        except Exception as exc:
            elapsed = time.perf_counter() - start
            # Do not include exception text: it can contain request data or secrets.
            raise LLMRequestError(
                "API 请求失败（{}）；请检查网络、密钥、模型名称和服务状态。".format(
                    type(exc).__name__
                ), elapsed
            ) from None
        elapsed = time.perf_counter() - start
        raw_response = response.model_dump(mode="json")
        choice = response.choices[0] if response.choices else None
        result = {
            "content": choice.message.content if choice else None,
            "model": response.model,
            "response_id": response.id,
            "finish_reason": choice.finish_reason if choice else None,
            "usage": raw_response.get("usage"),
            "elapsed_seconds": elapsed,
            "raw_response": raw_response,
        }
        sdk_calls = getattr(choice.message, "tool_calls", None) if choice else None
        finish = result["finish_reason"]
        if tools is not None or sdk_calls or finish == "tool_calls":
            calls = [ToolCall.from_sdk(call) for call in (sdk_calls or [])]
            result.update(tool_calls=calls, assistant_tool_message=None, tool_protocol_error=None)
            if finish == "tool_calls":
                try:
                    result["assistant_tool_message"] = build_assistant_tool_message(result["content"], calls)
                except ValueError as exc:
                    result["tool_protocol_error"] = str(exc)
            elif calls:
                result["tool_protocol_error"] = "Tool calls received without a complete tool_calls finish."
        return result

