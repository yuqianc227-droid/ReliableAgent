"""Construct model messages while keeping the stored conversation intact."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ContextConfig:
    context_limit: int = 4096
    max_output_tokens: int = 512
    safety_margin: int = 128
    history_budget: int = 512

    def __post_init__(self):
        if any(type(value) is not int or value < 0 for value in (
            self.context_limit, self.max_output_tokens, self.safety_margin, self.history_budget
        )):
            raise ValueError("预算参数必须是非负整数")
        self.input_budget(self.max_output_tokens)

    def input_budget(self, max_output_tokens):
        if type(max_output_tokens) is not int or max_output_tokens <= 0:
            raise ValueError("输出预算必须是正整数")
        budget = self.context_limit - max_output_tokens - self.safety_margin
        if budget <= 0:
            raise ValueError("上下文容量必须大于输出预算与安全余量之和")
        return budget


class ContextManager:
    def __init__(self, counter, strategy="full_history", config=None):
        if strategy not in ("full_history", "sliding_window"):
            raise ValueError("不支持的上下文策略")
        self.counter = counter
        self.strategy = strategy
        self.config = config if config is not None else ContextConfig()

    def build(self, system_prompt, history, user_input, *, max_output_tokens=None):
        """Return candidate messages and metadata, including whether they may be sent."""
        output_tokens = (self.config.max_output_tokens if max_output_tokens is None
                         else max_output_tokens)
        input_budget = self.config.input_budget(output_tokens)
        system = {"role": "system", "content": system_prompt}
        user = {"role": "user", "content": user_input}
        history = [message.copy() for message in history]
        if len(history) % 2 or any(
            message["role"] != ("user" if index % 2 == 0 else "assistant")
            for index, message in enumerate(history)
        ):
            raise ValueError("历史必须包含有序完整轮次")

        count = self.counter.count_messages
        full_messages = [system, *history, user]
        before = count(full_messages)
        required_tokens = count([system, user])
        kept = history
        if self.strategy == "sliding_window":
            kept = []
            if required_tokens <= input_budget and self.config.history_budget > 0:
                primer = count([])
                for start in range(len(history) - 2, -1, -2):
                    candidate = history[start:]
                    if count(candidate) - primer > self.config.history_budget:
                        break
                    if count([system, *candidate, user]) > input_budget:
                        break
                    kept = candidate

        messages = [system, *kept, user]
        after = count(messages) if self.strategy == "sliding_window" else before
        return messages, {
            "strategy": self.strategy,
            "estimated_input_tokens_before": before,
            "estimated_input_tokens_after": after,
            "required_input_tokens": required_tokens,
            "context_limit": self.config.context_limit,
            "max_output_tokens": output_tokens,
            "safety_margin": self.config.safety_margin,
            "input_budget": input_budget,
            "history_budget": self.config.history_budget if self.strategy == "sliding_window" else None,
            "original_history_turns": len(history) // 2,
            "retained_history_turns": len(kept) // 2,
            "dropped_history_turns": (len(history) - len(kept)) // 2,
            "within_budget": required_tokens <= input_budget and after <= input_budget,
            "tokenizer": self.counter.info(),
        }
