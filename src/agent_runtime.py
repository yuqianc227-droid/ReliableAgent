"""One bounded task per run, with a fresh tool-call ledger."""

from dataclasses import asdict, dataclass
from uuid import uuid4

from src.conversation import usage_totals
from src.llm_client import LLMRequestError
from src.tool_execution import ToolExecutor
from src.tool_protocol import ToolResult, build_assistant_tool_message, build_tool_message


@dataclass(frozen=True)
class RuntimeConfig:
    max_model_calls: int = 8
    max_admitted_tool_calls: int = 12
    max_output_tokens: int = 512

    def __post_init__(self):
        for name, value in asdict(self).items():
            if type(value) is not int or value < (1 if name == "max_output_tokens" else 0):
                raise ValueError(f"Invalid budget: {name}")


@dataclass
class TaskState:
    model_calls: int = 0
    tool_rounds: int = 0
    requested_tool_calls: int = 0
    admitted_tool_calls: int = 0
    handler_invocations: int = 0


@dataclass
class RuntimeResult:
    run_id: str
    task_id: str
    termination_reason: str
    answer: str | None
    state: TaskState
    history: list
    trace: list
    tools: list
    config: RuntimeConfig
    usage: dict


def execute_admitted(executor, calls):
    """Always return a result for every ID, even after an unsafe write."""
    results = []
    unsafe = False
    for call in calls:
        if unsafe:
            result = ToolResult(call.id, call.name, "skipped", False, "not_invoked",
                                None, "Stopped after uncertain write.", 0.0)
        else:
            result = executor.execute(call)
            # Includes a duplicate carrying the previous unknown effect.
            unsafe = result.effect_state == "unknown"
        results.append(result)
    return results, unsafe


class AgentRuntime:
    def __init__(self, client, registry, context_manager, config=None, *, guard=None):
        self.client = client
        self.registry = registry
        self.context = context_manager
        self.config = config or RuntimeConfig()
        self.guard = guard

    def run(self, system_prompt, user_input):
        cfg = self.config
        executor = ToolExecutor(self.registry, guard=self.guard)
        tools = self.registry.schemas()
        state = TaskState()
        history = [{"role": "system", "content": system_prompt},
                   {"role": "user", "content": user_input}]
        trace = []
        run_id, task_id = uuid4().hex, uuid4().hex

        def finish(reason, answer=None):
            if trace:
                trace[-1]["counters"] = asdict(state)
                trace[-1]["termination_reason"] = reason
            totals = usage_totals(trace)
            return RuntimeResult(run_id, task_id, reason, answer, state, history, trace,
                                 tools, cfg, totals)

        while state.model_calls < cfg.max_model_calls:
            messages, context = self.context.build(history, tools, max_output_tokens=cfg.max_output_tokens)
            row = {"context": context, "request_id": None, "tool_results": [],
                   "usage": None, "finish_reason": None, "elapsed_seconds": None}
            trace.append(row)
            if not context["within_budget"]:
                row.update(status="local_rejection", api_called=False)
                return finish("context_budget_exceeded")

            row.update(request_id=uuid4().hex, messages=messages,
                       request_parameters={"model": self.client.model, "max_tokens": cfg.max_output_tokens,
                                           "tool_choice": "auto", "stream": False,
                                           "extra_body": {"thinking": {"type": "disabled"}}})
            state.model_calls += 1
            try:
                response = self.client.chat(messages, max_tokens=cfg.max_output_tokens,
                                            tools=tools, tool_choice="auto")
            except LLMRequestError as exc:
                row.update(status="api_error", elapsed_seconds=exc.elapsed_seconds)
                return finish("api_error")

            calls = response.get("tool_calls") or []
            content = response.get("content")
            reason = response.get("finish_reason")
            row.update(status="response", response={k: v for k, v in response.items()
                                                    if k != "tool_calls"},
                       tool_calls=calls, finish_reason=reason,
                       usage=response.get("usage"), elapsed_seconds=response.get("elapsed_seconds"))
            if not isinstance(calls, list):
                return finish("protocol_error")
            state.requested_tool_calls += len(calls)
            if reason in ("length", "content_filter"):
                return finish(reason)
            if response.get("tool_protocol_error"):
                return finish("protocol_error")
            if reason == "stop" and not calls:
                if not isinstance(content, str) or not content.strip():
                    return finish("empty_response")
                history.append({"role": "assistant", "content": content})
                return finish("stop", content)
            if not reason and not calls and not content:
                return finish("empty_response")
            if reason != "tool_calls":
                return finish("protocol_error")
            try:
                assistant = build_assistant_tool_message(content, calls)
            except ValueError:
                return finish("protocol_error")

            state.tool_rounds += 1
            if state.model_calls >= cfg.max_model_calls:
                return finish("model_budget_exceeded")
            if state.admitted_tool_calls + len(calls) > cfg.max_admitted_tool_calls:
                return finish("tool_budget_exceeded")
            state.admitted_tool_calls += len(calls)
            results, unsafe = execute_admitted(executor, calls)
            state.handler_invocations += sum(r.handler_invoked for r in results)
            row.update(tool_results=results, counters=asdict(state))
            history.append(assistant)
            history.extend(build_tool_message(r) for r in results)
            if unsafe:
                return finish("unsafe_effect_state")
        return finish("model_budget_exceeded")
