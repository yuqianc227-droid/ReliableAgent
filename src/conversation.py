"""In-memory conversation state for the stateless Lesson 01 client."""

from collections import Counter
from datetime import datetime, timezone

from src.llm_client import LLMRequestError

TOKEN_FIELDS = (
    "prompt_tokens", "completion_tokens", "total_tokens",
    "prompt_cache_hit_tokens", "prompt_cache_miss_tokens",
)


def usage_totals(records):
    """Summarize known values and count missing measurements separately."""
    local_rejections = sum(row.get("api_called") is False for row in records)
    records = [row for row in records if row.get("api_called") is not False]
    totals = {
        "local_rejections": local_rejections,
        "request_count": len(records),
        "unknown_usage_requests": sum(row["usage"] is None for row in records),
        "status_counts": dict(Counter(row["status"] for row in records)),
        "finish_reason_counts": dict(Counter(
            row["finish_reason"] for row in records if row["finish_reason"] is not None
        )),
        "unknown_finish_reason_requests": sum(row["finish_reason"] is None for row in records),
    }
    for field in (*TOKEN_FIELDS, "elapsed_seconds"):
        values = []
        for row in records:
            value = (row["elapsed_seconds"] if field == "elapsed_seconds"
                     else (row["usage"] or {}).get(field))
            if value is not None:
                values.append(value)
        totals[field] = {
            "known_sum": sum(values) if values else None,
            "unknown_requests": len(records) - len(values),
        }
    return totals


class ConversationManager:
    def __init__(self, client, system_prompt, context_manager=None):
        self.client = client
        self._system_prompt = system_prompt
        self._sessions = {}
        self.context_manager = context_manager

    def create(self, session_id, history=()):
        """Create a session, optionally seeded with fixed User/Assistant pairs."""
        if session_id in self._sessions:
            raise ValueError("会话已存在")
        messages = []
        for index, message in enumerate(history):
            role = "user" if index % 2 == 0 else "assistant"
            if message["role"] != role or not isinstance(message["content"], str):
                raise ValueError("历史必须由 User/Assistant 轮次组成")
            messages.append({"role": role, "content": message["content"]})
        if len(messages) % 2:
            raise ValueError("历史必须包含完整轮次")
        self._sessions[session_id] = {"history": messages, "calls": []}

    def get_history(self, session_id):
        return [message.copy() for message in self._sessions[session_id]["history"]]

    def get_usage(self, session_id):
        return usage_totals(self._sessions[session_id]["calls"])

    def clear(self, session_id):
        """Reset both history and resource counters for this session."""
        session = self._sessions[session_id]
        session["history"].clear()
        session["calls"].clear()

    def build_messages(self, session_id, user_input):
        return self._build_context(session_id, user_input)[0]

    def _build_context(self, session_id, user_input, max_tokens=None):
        history = self.get_history(session_id)
        if self.context_manager is not None:
            return self.context_manager.build(
                self._system_prompt, history, user_input, max_output_tokens=max_tokens
            )
        return [
            {"role": "system", "content": self._system_prompt},
            *history,
            {"role": "user", "content": user_input},
        ], None

    def send(self, session_id, user_input, max_tokens=None):
        """Return one request or local rejection record. Commit complete turns only."""
        if max_tokens is None:
            max_tokens = (self.context_manager.config.max_output_tokens
                          if self.context_manager is not None else 512)
        messages, context = self._build_context(session_id, user_input, max_tokens)
        session = self._sessions[session_id]
        record = {
            "session_id": session_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "requested_model": self.client.model,
            "response_model": None,
            "response_id": None,
            "request_parameters": {
                "max_tokens": max_tokens, "stream": False,
                "thinking": {"type": "disabled"},
            },
            "messages": messages,
            "output": None,
            "finish_reason": None,
            "status": "failed",
            "context_committed": False,
            "usage": None,
            "elapsed_seconds": None,
            "error": None,
            "api_called": True,
            "context": context,
        }
        if context is not None and not context["within_budget"]:
            subject = ("System Prompt 和当前输入" if context["required_input_tokens"] > context["input_budget"]
                       else "完整输入")
            record.update(
                status="budget_rejected", api_called=False,
                error={"type": "BudgetExceeded",
                       "message": f"{subject}超出输入预算 {context['input_budget']}，未调用 API。"},
            )
            session["calls"].append({"api_called": False})
            return record

        try:
            response = self.client.chat(messages, max_tokens=max_tokens)
        except LLMRequestError as exc:
            record["error"] = {"type": type(exc).__name__, "message": str(exc)}
            record["elapsed_seconds"] = exc.elapsed_seconds
        else:
            output = response["content"]
            finish = response["finish_reason"]
            usage = response["usage"]
            record.update(
                status="success", output=output, finish_reason=finish,
                response_model=response["model"], response_id=response["response_id"],
                usage={field: usage.get(field) for field in TOKEN_FIELDS}
                if usage is not None else None,
                elapsed_seconds=response["elapsed_seconds"],
            )
            if finish == "stop" and isinstance(output, str) and output.strip():
                session["history"].extend([
                    {"role": "user", "content": user_input},
                    {"role": "assistant", "content": output},
                ])
                record["context_committed"] = True
        session["calls"].append({
            "usage": record["usage"].copy() if record["usage"] is not None else None,
            "elapsed_seconds": record["elapsed_seconds"],
            "status": record["status"],
            "finish_reason": record["finish_reason"],
            "context": context,
        })
        return record
