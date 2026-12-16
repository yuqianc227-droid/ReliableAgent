"""Build bounded request snapshots from complete native tool rounds."""

from copy import deepcopy

from src.context_manager import ContextConfig
from src.tool_protocol import ToolCall, validate_tool_batch


def split_blocks(history):
    """Validate even the blocks that might be dropped."""
    blocks = []
    i = 0
    while i < len(history):
        assistant = history[i]
        raw = assistant.get("tool_calls")
        if (assistant.get("role") != "assistant" or not isinstance(raw, list)
                or not isinstance(assistant.get("content"), (str, type(None)))):
            raise ValueError("Expected an assistant tool batch.")
        try:
            calls = [ToolCall(c["id"], c["function"]["name"], c["function"]["arguments"],
                              c["type"]) for c in raw]
        except (KeyError, TypeError) as exc:
            raise ValueError("Malformed tool call.") from exc
        validate_tool_batch(calls)
        end = i + 1 + len(calls)
        results = history[i+1:end]
        if len(results) != len(calls) or any(
            msg.get("role") != "tool" or msg.get("tool_call_id") != call.id
            or not isinstance(msg.get("content"), str)
            for call, msg in zip(calls, results)
        ):
            raise ValueError("Missing or mismatched tool results.")
        blocks.append(history[i:end])
        i = end
    return blocks


class ToolAwareContextManager:
    def __init__(self, counter, strategy="full_history", config=None):
        if strategy not in ("full_history", "block_sliding_window"):
            raise ValueError("Unsupported tool context strategy.")
        self.counter = counter
        self.strategy = strategy
        self.config = config or ContextConfig()

    def build(self, history, tools, *, max_output_tokens=None):
        if len(history) < 2 or [m.get("role") for m in history[:2]] != ["system", "user"]:
            raise ValueError("A task requires system and user messages.")
        blocks = split_blocks(history[2:])
        cfg = self.config
        output = cfg.max_output_tokens if max_output_tokens is None else max_output_tokens
        budget = cfg.input_budget(output)
        count = self.counter.count_tool_request
        before = count(history, tools)
        required = history[:2] + (blocks[-1] if blocks else [])
        minimum = count(required, tools)
        kept = len(blocks)
        messages, after = history, before
        window = self.strategy == "block_sliding_window"
        if window and blocks:
            # The newest block is mandatory. Only older blocks use the history allowance.
            messages, after, kept = required, minimum, 1
            for block in reversed(blocks[:-1]):
                candidate = history[:2] + block + messages[2:]
                size = count(candidate, tools)
                if (minimum > budget or size > budget or cfg.history_budget == 0
                        or size - minimum > cfg.history_budget):
                    break
                messages, after, kept = candidate, size, kept + 1
        return deepcopy(messages), {
            "strategy": self.strategy, "input_budget": budget, "max_output_tokens": output,
            "context_limit": cfg.context_limit, "safety_margin": cfg.safety_margin,
            "history_budget": cfg.history_budget if window else None,
            "original_blocks": len(blocks), "retained_blocks": kept,
            "dropped_blocks": len(blocks) - kept,
            "estimated_input_tokens_before": before, "estimated_input_tokens_after": after,
            "required_input_tokens": minimum, "within_budget": max(minimum, after) <= budget,
            "tokenizer": {**self.counter.info(), "method": "compact JSON(messages,tools,tool_choice)"},
        }
