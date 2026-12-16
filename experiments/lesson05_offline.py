"""Deterministic E17/E18 fixtures. No SDK client or credentials required."""

from copy import deepcopy
from dataclasses import asdict
from unittest.mock import Mock
from uuid import uuid4

from src.agent_runtime import AgentRuntime, RuntimeConfig, TaskState
from src.context_manager import ContextConfig
from src.llm_client import LLMRequestError
from src.mock_retail import MockRetail
from src.tool_context import ToolAwareContextManager
from src.tool_execution import ToolExecutor
from src.tool_protocol import ToolCall, build_tool_round


def order(cid):
    return ToolCall(cid, "get_order_details", '{"order_id":"ORD-101"}')


def batch(*calls):
    return dict(content=None, finish_reason="tool_calls", tool_calls=list(calls))


DONE = dict(content="done", finish_reason="stop")
WRITE = ToolCall("w", "return_items", '{"order_id":"ORD-101","quantity":1}')


class UncertainRetail(MockRetail):
    def return_items(self, order_id, quantity):
        super().return_items(order_id, quantity)
        raise RuntimeError("lost acknowledgement")


def run_e17(counter):
    a, b = order("a"), order("b")
    bad = ToolCall("bad", a.name, "{}")
    missing = ToolCall("u", "missing", "{}")
    # Expected counters: requests, valid rounds, candidates, admitted, invoked.
    cases = [
        ("direct", [DONE], "stop", (1, 0, 0, 0, 0), []),
        ("single", [batch(a), DONE], "stop", (2, 1, 1, 1, 1), ["success"]),
        ("multiple", [batch(a), batch(b), DONE], "stop", (3, 2, 2, 2, 2), ["success"]*2),
        ("same_batch", [batch(a, b), DONE], "stop", (2, 1, 2, 2, 2), ["success"]*2),
        ("correct", [batch(bad), batch(a), DONE], "stop", (3, 2, 2, 2, 1), ["schema_error", "success"]),
        ("unknown", [batch(missing), DONE], "stop", (2, 1, 1, 1, 0), ["unknown_tool"]),
        ("duplicate", [batch(a), batch(a), DONE], "stop", (3, 2, 2, 2, 1), ["success", "duplicate_call"]),
        ("over_batch", [batch(a, b)], "tool_budget_exceeded", (1, 1, 2, 0, 0), []),
        ("last", [batch(a)], "model_budget_exceeded", (1, 1, 1, 0, 0), []),
        ("length", [dict(batch(a), finish_reason="length")], "length", (1, 0, 1, 0, 0), []),
        ("invalid", [batch(a, a)], "protocol_error", (1, 0, 2, 0, 0), []),
        ("api", [LLMRequestError("offline", None)], "api_error", (1, 0, 0, 0, 0), []),
        ("uncertain", [batch(WRITE)], "unsafe_effect_state", (1, 1, 1, 1, 1), ["execution_error"]),
        ("interrupt", [batch(WRITE, a)], "unsafe_effect_state", (1, 1, 2, 2, 1), ["execution_error", "skipped"]),
        ("blocked", [batch(WRITE), DONE], "stop", (2, 1, 1, 1, 0), ["blocked"]),
        ("authorized", [batch(WRITE), DONE], "stop", (2, 1, 1, 1, 1), ["success"]),
        ("isolation", [batch(a), DONE], "stop", (2, 1, 1, 1, 1), ["success"]),
    ]
    for name, script, reason, counts, statuses in cases:
        uncertain = name in ("uncertain", "interrupt")
        authorized = uncertain or name == "authorized"
        shop = UncertainRetail() if uncertain else MockRetail()
        client = Mock(model="scripted")
        client.chat.side_effect = script
        config = RuntimeConfig(max_model_calls=1 if name == "last" else 8,
                               max_admitted_tool_calls=1 if name == "over_batch" else 12)

        def allow(definition, args):
            return not definition.is_mutating or (
                definition.name == "return_items" and args == {"order_id": "ORD-101", "quantity": 1})

        runtime = AgentRuntime(client, shop.registry(), ToolAwareContextManager(counter),
                               config, guard=allow if authorized else None)
        result = runtime.run("offline", name)
        tools = [t for row in result.trace for t in row["tool_results"]]
        state = result.state
        passed = (state == TaskState(*counts) and result.termination_reason == reason
                  and client.chat.call_count == counts[0]
                  and [t.status for t in tools] == statuses
                  and shop.orders["ORD-101"]["returned"] == int(authorized)
                  and state.model_calls <= config.max_model_calls
                  and state.handler_invocations <= state.admitted_tool_calls
                  <= min(state.requested_tool_calls, config.max_admitted_tool_calls))
        if uncertain:
            passed &= (tools[0].effect_state == "unknown"
                       and [m["tool_call_id"] for m in result.history[3:]]
                       == [t.tool_call_id for t in tools]
                       and all(t.effect_state == "not_invoked" for t in tools[1:]))
        if name == "isolation":
            client.chat.side_effect = script
            second = runtime.run("offline", name)
            passed &= (second.task_id != result.task_id and second.state == state
                       and second.history == result.history)
            yield dict(asdict(second), case_id="isolation_repeat", passed=passed)
        yield dict(asdict(result), case_id=name, passed=passed, expected_reason=reason,
                   expected_state=asdict(TaskState(*counts)), expected_statuses=statuses)


def run_e18(counter):
    registry = MockRetail().registry()
    tools = registry.schemas()
    executor = ToolExecutor(registry)
    base = [{"role": "system", "content": "system"}, {"role": "user", "content": "task"}]

    def block(*ids):
        calls = [order(cid) for cid in ids]
        return build_tool_round(None, calls, executor.execute_batch(calls))

    old, latest = block("old"), block("x", "y")
    history = base + old + latest
    original = deepcopy(history)
    minimum = counter.count_tool_request(base + latest, tools)
    for name, budget, strategy, expected, allowed in [
        ("full", 4096, "full_history", history, True),
        ("full_over", minimum, "full_history", history, False),
        ("exact", minimum, "block_sliding_window", base + latest, True),
        ("required_over", minimum-1, "block_sliding_window", base + latest, False),
    ]:
        cfg = ContextConfig(context_limit=budget+640)
        messages, meta = ToolAwareContextManager(counter, strategy, cfg).build(history, tools)
        passed = (messages == expected and meta["within_budget"] == allowed
                  and minimum > counter.count_tool_request(base + latest, [])
                  and history == original)
        yield dict(run_id=uuid4().hex, task_id=uuid4().hex, case_id=name, passed=passed,
                   context=meta, messages=messages, tools=tools, history=history)
    wrong = deepcopy(history)
    wrong[-1]["tool_call_id"] = "x"
    for name, invalid in [("orphan", base + latest[1:]), ("missing", history[:-1]),
                          ("wrong_id", wrong)]:
        try:
            ToolAwareContextManager(counter).build(invalid, tools)
        except ValueError:
            rejected = True
        else:
            rejected = False
        yield dict(run_id=uuid4().hex, task_id=uuid4().hex, case_id=name,
                   history=invalid, passed=rejected, rejected=rejected)
