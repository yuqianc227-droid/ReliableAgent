import json
import unittest
from unittest.mock import Mock

from experiments.lesson05_offline import DONE, WRITE, UncertainRetail, batch, order, run_e17
from experiments.lesson05_runtime import evaluate, task_guard
from src.agent_runtime import AgentRuntime, RuntimeConfig, execute_admitted
from src.context_manager import ContextConfig
from src.llm_client import LLMRequestError
from src.mock_retail import MockRetail
from src.tool_context import ToolAwareContextManager
from src.tool_execution import ToolExecutor
from src.tool_protocol import ToolCall


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.shop = MockRetail()
        self.client = Mock(model="offline")
        self.counter = Mock()
        self.counter.info.return_value = {}
        self.counter.count_tool_request.return_value = 10
        self.context = ToolAwareContextManager(self.counter)

    def task(self, *script, guard=None, **limits):
        self.client.chat.side_effect = script
        runtime = AgentRuntime(self.client, self.shop.registry(), self.context,
                               RuntimeConfig(**limits), guard=guard)
        return runtime.run("system", "user")

    def test_e17(self):
        rows = list(run_e17(self.counter))
        self.assertEqual(len(rows), 18)
        self.assertEqual(len({row["task_id"] for row in rows}), len(rows))
        for row in rows:
            self.assertTrue(row["passed"], row["case_id"])

    def test_finish_and_protocol_failures(self):
        for reply, reason in [
            (dict(DONE, content=" "), "empty_response"),
            ({}, "empty_response"),
            (dict(DONE, finish_reason="content_filter"), "content_filter"),
            (dict(DONE, tool_calls=[order("a")]), "protocol_error"),
            (batch(), "protocol_error"),
            (batch(order("a"), order("!")), "protocol_error"),
            (dict(batch(order("a")), tool_protocol_error="bad"), "protocol_error"),
        ]:
            with self.subTest(reply=reply):
                result = self.task(reply)
                self.assertEqual(result.termination_reason, reason)
                self.assertEqual(result.state.handler_invocations, 0)
                self.assertEqual(result.state.tool_rounds, 0)

    def test_zero_and_invalid_budgets(self):
        for kwargs in [{"max_model_calls": -1}, {"max_admitted_tool_calls": True},
                       {"max_output_tokens": 0}]:
            with self.assertRaises(ValueError):
                RuntimeConfig(**kwargs)
        self.assertEqual(self.task(max_model_calls=0).state.model_calls, 0)
        self.client.chat.assert_not_called()
        result = self.task(batch(order("a")), max_admitted_tool_calls=0)
        self.assertEqual(result.termination_reason, "tool_budget_exceeded")
        self.assertEqual(result.state.handler_invocations, 0)

    def test_last_auto_and_cumulative_budget(self):
        result = self.task(batch(order("a")), batch(order("b"), order("c")),
                           max_admitted_tool_calls=2, max_output_tokens=88)
        self.assertEqual(result.state.admitted_tool_calls, 1)
        self.assertEqual(result.state.requested_tool_calls, 3)
        self.assertEqual(result.state.handler_invocations, 1)
        result = self.task(batch(order("a")), max_model_calls=1)
        self.assertEqual(self.client.chat.call_args.kwargs["tool_choice"], "auto")
        self.assertEqual(result.state.handler_invocations, 0)

    def test_local_rejection(self):
        self.counter.count_tool_request.return_value = 10000
        result = self.task()
        self.assertEqual(result.termination_reason, "context_budget_exceeded")
        self.assertEqual(result.usage["local_rejections"], 1)
        self.assertEqual(result.usage["request_count"], 0)
        self.assertEqual(result.usage["unknown_usage_requests"], 0)
        self.client.chat.assert_not_called()

    def test_local_rejection_after_measured_request(self):
        # Only the follow-up containing the tool round exceeds the input budget.
        self.counter.count_tool_request.side_effect = lambda messages, tools: (
            10000 if len(messages) > 2 else 10)
        result = self.task(dict(batch(order("a")), usage={"total_tokens": 11},
                                elapsed_seconds=0.25))
        self.client.chat.assert_called_once()
        self.assertEqual(result.termination_reason, "context_budget_exceeded")
        self.assertEqual(result.usage["local_rejections"], 1)
        self.assertEqual(result.usage["request_count"], 1)
        self.assertEqual(result.usage["unknown_usage_requests"], 0)
        self.assertEqual(result.usage["total_tokens"], {"known_sum": 11, "unknown_requests": 0})
        self.assertEqual(result.usage["elapsed_seconds"], {"known_sum": 0.25, "unknown_requests": 0})

    def test_trace_survives_window_and_failure(self):
        self.context = ToolAwareContextManager(self.counter, "block_sliding_window",
                                               ContextConfig(history_budget=0))
        result = self.task(dict(batch(order("a")), usage={"total_tokens": 11}),
                           batch(order("b")), LLMRequestError("private", 0.2))
        self.assertEqual(result.usage["total_tokens"], {"known_sum": 11, "unknown_requests": 2})
        self.assertEqual(result.usage["request_count"], 3)
        self.assertEqual(result.trace[-1]["context"]["dropped_blocks"], 1)
        self.assertEqual(len(result.history), 6)
        self.assertEqual(result.trace[-1]["messages"], result.history[:2] + result.history[-2:])
        self.assertNotIn("private", str(result.trace))

    def test_effects_and_single_permission(self):
        repeat = ToolCall("new", WRITE.name, WRITE.arguments)
        result = self.task(batch(WRITE, repeat), DONE, guard=task_guard("return"))
        first, second = [json.loads(m["content"]) for m in result.history[3:5]]
        self.assertTrue(first["handler_invoked"])
        self.assertEqual(first["effect_state"], "committed")
        self.assertFalse(second["handler_invoked"])
        self.assertEqual(second["status"], "blocked")
        self.assertEqual(self.shop.orders["ORD-101"]["returned"], 1)

    def test_wrong_scope_and_business_refusal(self):
        refused = ToolCall("r", WRITE.name, '{"order_id":"ORD-202","quantity":1}')
        result = self.task(batch(WRITE, refused), dict(DONE, content="return_not_available"),
                           guard=task_guard("refused"))
        self.assertEqual(json.loads(result.history[3]["content"])["status"], "blocked")
        self.assertEqual(json.loads(result.history[4]["content"])["effect_state"], "no_effect")
        self.assertTrue(evaluate("refused", self.shop, result)["passed"])

    def test_unknown_duplicate_stops_remainder(self):
        shop = UncertainRetail()
        executor = ToolExecutor(shop.registry(), guard=task_guard("return"))
        executor.execute(WRITE)
        results, unsafe = execute_admitted(executor, [WRITE, order("a")])
        self.assertTrue(unsafe)
        self.assertEqual([r.status for r in results], ["duplicate_call", "skipped"])
        self.assertFalse(any(r.handler_invoked for r in results))
        self.shop = UncertainRetail()
        result = self.task(batch(WRITE), guard=task_guard("return"))
        self.assertEqual(json.loads(result.history[-1]["content"])["effect_state"], "unknown")

    def test_evidence_required_and_order_flexible(self):
        answer = dict(DONE, content="pending|2599")
        self.assertFalse(evaluate("mixed", self.shop, self.task(answer))["passed"])
        product = ToolCall("p", "get_product_details", '{"product_id":"SKU-101"}')
        pending = ToolCall("o", "get_order_details", '{"order_id":"ORD-202"}')
        for pair in [(product, pending), (pending, product)]:
            result = self.task(batch(*pair), answer)
            self.assertTrue(evaluate("mixed", self.shop, result)["passed"])

    def test_calculation_requires_prior_observation(self):
        product = ToolCall("p", "get_product_details", '{"product_id":"SKU-101"}')
        total = ToolCall("t", "calculate_total", '{"unit_price_cents":2599,"quantity":3}')
        answer = dict(DONE, content="7797")
        guessed = self.task(batch(product, total), answer)
        observed = self.task(batch(product), batch(total), answer)
        self.assertFalse(evaluate("total", self.shop, guessed)["passed"])
        self.assertTrue(evaluate("total", self.shop, observed)["passed"])
