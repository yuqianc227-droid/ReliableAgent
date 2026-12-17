"""Capture the actual SDK request with all network connections disabled."""

import json
import importlib
import os
from unittest.mock import patch

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"


def probe(model, parameters, tools):
    captured = []

    def reject_network(*args, **kwargs):
        raise AssertionError("Network disabled for E20")

    with patch("socket.socket.connect", reject_network), patch(
        "socket.socket.connect_ex", reject_network
    ), patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-placeholder"}):
        import httpx
        from tau2.data_model.message import UserMessage
        from tau2.utils import llm_utils

        completion = llm_utils.completion

        def check_options(**kwargs):
            assert kwargs["num_retries"] == 0
            return completion(**kwargs)

        def send(client, request, **kwargs):
            assert request.url.host == "api.deepseek.com"
            assert request.url.path.endswith("/chat/completions")
            assert request.headers["Authorization"] == "Bearer offline-placeholder"
            captured.append(json.loads(request.read()))
            return httpx.Response(200, request=request, json={
                "id": "e20-mock", "object": "chat.completion", "created": 0,
                "model": "deepseek-flash", "choices": [{
                    "index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "offline"},
                }],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4,
                          "prompt_cache_hit_tokens": 1, "prompt_cache_miss_tokens": 2},
            })

        assert llm_utils.litellm.drop_params is True
        assert llm_utils.litellm.cache is None
        # The SDK fixture supplies token counts. Avoid loading a remote tokenizer.
        with (patch.object(importlib.import_module("litellm.main"), "_get_encoding", return_value=None),
              patch.object(llm_utils, "completion", check_options),
              patch.object(httpx.Client, "send", send)):
            messages = [UserMessage(role="user", content="offline")]
            reply = llm_utils.generate(model, messages, **parameters)
            llm_utils.generate(model, messages, tools=tools, **parameters)

    assert reply.content == "offline"
    assert len(captured) == 2
    for body in captured:
        assert body["model"] == "deepseek-flash"
        assert body["thinking"] == {"type": "disabled"}
        assert body["temperature"] == 0.0
        assert body.get("stream", False) is False
    assert captured[1]["tool_choice"] == "auto"
    assert len(captured[1]["tools"]) == len(tools)
    return {"request_body": captured[0], "mock_requests": len(captured),
            "agent_tool_count": len(captured[1]["tools"]), "official_usage": reply.usage,
            "official_mock_cost": reply.cost, "real_requests": 0}
