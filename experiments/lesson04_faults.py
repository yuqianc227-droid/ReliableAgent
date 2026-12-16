"""E16 deterministic offline tool faults with an isolated in-memory environment."""

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone

from src.mock_retail import MockRetail, OrderArgs
from src.tool_execution import ToolDefinition, ToolExecutor
from src.tool_protocol import ToolCall

ORDER = '{"order_id":"ORD-101"}'
RETURN = '{"order_id":"ORD-101","quantity":1}'


def run_e16():
    env = MockRetail()
    registry = env.registry()

    def throwing(order_id):
        raise RuntimeError("internal exception details")

    def unserializable(order_id):
        return {"value": float("inf")}

    def write_then_raise(order_id):
        env.orders[order_id]["returned"] += 1
        raise RuntimeError("no reliable commit result")

    def guard_error(definition, arguments):
        raise RuntimeError("authorization unavailable")

    registry.register(ToolDefinition("throwing", "Offline exception fixture.", OrderArgs, throwing))
    registry.register(ToolDefinition("unserializable", "Offline result fixture.", OrderArgs, unserializable))
    registry.register(ToolDefinition("write_then_raise", "Offline write exception fixture.",
                                     OrderArgs, write_then_raise, is_mutating=True))
    default = ToolExecutor(registry)
    failed_guard = ToolExecutor(registry, guard=guard_error)
    # This authorization applies only to the isolated synthetic fault fixture.
    permitted = ToolExecutor(registry, guard=lambda definition, _: definition.name == "write_then_raise")
    rows = []

    def record(case, executor, call, expected, invoked=False, changed=False, effect="not_invoked"):
        before = deepcopy(env.orders)
        result = executor.execute(call)
        state_changed = before != env.orders
        passed = (result.status, result.handler_invoked, state_changed, result.effect_state) == (
            expected, invoked, changed, effect,
        )
        rows.append({
            "case_id": case, "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw_tool_call": asdict(call), "tool_result": asdict(result),
            "expected_status": expected, "actual_status": result.status,
            "expected_handler_invoked": invoked, "handler_invoked": result.handler_invoked,
            "expected_environment_changed": changed, "environment_changed": state_changed,
            "expected_effect_state": effect, "passed": passed,
        })

    fixtures = (
        ("unknown", "missing_tool", ORDER, "unknown_tool"),
        ("syntax", "get_order_details", "{", "json_error"),
        ("duplicate_key", "get_order_details", '{"order_id":"ORD-101","order_id":"ORD-202"}', "json_error"),
        ("nonstandard", "calculate_total", '{"unit_price_cents":NaN,"quantity":1}', "json_error"),
        ("overflow", "calculate_total", '{"unit_price_cents":1e500,"quantity":1}', "json_error"),
        ("list_root", "get_order_details", "[]", "schema_error"),
        ("missing_field", "get_order_details", "{}", "schema_error"),
        ("wrong_type", "calculate_total", '{"unit_price_cents":1,"quantity":true}', "schema_error"),
        ("extra_field", "return_items", '{"order_id":"ORD-101","quantity":1,"confirmed":true}', "schema_error"),
        ("range", "calculate_total", '{"unit_price_cents":1,"quantity":0}', "schema_error"),
        ("blocked", "return_items", RETURN, "blocked"),
    )
    for case, name, args, expected in fixtures:
        record(case, default, ToolCall(case, name, args), expected)

    record("guard_error", failed_guard, ToolCall("guard", "return_items", RETURN), "guard_error")
    record("handler_exception", default, ToolCall("throw", "throwing", ORDER),
           "execution_error", invoked=True, effect="not_applicable")
    record("invalid_result", default, ToolCall("result", "unserializable", ORDER),
           "result_error", invoked=True, effect="not_applicable")
    record("business_failure", default, ToolCall("missing", "get_order_details", '{"order_id":"ORD-999"}'),
           "business_error", invoked=True, effect="not_applicable")

    read = ToolCall("reused", "get_order_details", ORDER)
    record("initial_read", default, read, "success", invoked=True, effect="not_applicable")
    record("repeat_read", default, read, "duplicate_call", effect="not_applicable")
    record("conflicting_id", default, ToolCall("reused", "get_order_details", '{"order_id":"ORD-202"}'),
           "id_conflict")

    write = ToolCall("write", "write_then_raise", ORDER)
    record("write_then_raise", permitted, write, "execution_error", invoked=True, changed=True, effect="unknown")
    record("repeat_unknown_write", permitted, write, "duplicate_call", effect="unknown")
    return rows
