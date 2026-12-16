import json
import os
import unittest
from unittest.mock import Mock, patch

from openai.types.chat import ChatCompletion

from experiments.lesson04_faults import run_e16
from experiments.lesson04_tools import ORDER, run_online, summarize_online
from src.llm_client import LLMClient, LLMRequestError
from src.mock_retail import MockRetail, OrderArgs
from src.strict_json import NonfiniteNumber, strict_json_loads
from src.structured_output import StructuredOutputPipeline
from src.tool_execution import ToolDefinition, ToolExecutor, ToolOutcome, ToolRegistry
from src.tool_protocol import ToolCall, ToolResult, build_assistant_tool_message, build_tool_message, build_tool_round


ARGS = '{"order_id":"ORD-101"}'
RETURN = '{"order_id":"ORD-101","quantity":1}'


def model_reply(calls=(), *, content=None, finish="tool_calls"):
    return {
        "content": content, "finish_reason": finish, "tool_calls": list(calls),
        "assistant_tool_message": build_assistant_tool_message(content, calls) if calls and finish == "tool_calls" else None,
        "model": "mock", "response_id": "mock-response", "usage": {"total_tokens": 12},
        "elapsed_seconds": 0.1,
    }


class RegistryTests(unittest.TestCase):
    def test_schema_and_duplicate(self):
        registry = ToolRegistry()

        def lookup(*, order_id):
            return {"order_id": order_id}

        definition = ToolDefinition("lookup", "Read order details.", OrderArgs, lookup)
        registry.register(definition)
        self.assertIs(registry.get("lookup"), definition)
        self.assertIsNone(registry.get("missing"))
        function = registry.schemas()[0]["function"]
        self.assertEqual(function["name"], "lookup")
        self.assertFalse(function["parameters"]["additionalProperties"])
        self.assertEqual(function["parameters"]["required"], ["order_id"])
        self.assertNotIn("strict", function)
        with self.assertRaises(ValueError):
            registry.register(definition)

    def test_bad_metadata_and_unsupported_signatures(self):
        def good(order_id):
            pass

        def positional(order_id, /):
            pass

        def generic(**kwargs):
            pass

        async def asynchronous(order_id):
            pass

        invalid = [
            ToolDefinition("invalid name", "desc", OrderArgs, good),
            ToolDefinition("name", " ", OrderArgs, good),
            ToolDefinition("name", "desc", OrderArgs, good, is_mutating=1),
            ToolDefinition("name", "desc", dict, good),
            ToolDefinition("name", "desc", OrderArgs, object()),
            ToolDefinition("name", "desc", OrderArgs, lambda other: other),
            ToolDefinition("name", "desc", OrderArgs, lambda order_id, other=0: order_id),
            ToolDefinition("name", "desc", OrderArgs, positional),
            ToolDefinition("name", "desc", OrderArgs, generic),
            ToolDefinition("name", "desc", OrderArgs, asynchronous),
        ]
        registry = ToolRegistry()
        for definition in invalid:
            with self.subTest(definition=definition), self.assertRaises(ValueError):
                registry.register(definition)
        self.assertEqual(registry.schemas(), [])


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.env = MockRetail()
        self.registry = self.env.registry()
        self.executor = ToolExecutor(self.registry)

    def tracked(self, handler, *, mutating=False):
        def invoke(order_id):
            return handler(order_id)

        self.registry.register(ToolDefinition("tracked", "Test fixture.", OrderArgs, invoke, mutating))

    def test_valid_read_and_unknown_tool(self):
        result = self.executor.execute(ToolCall("one", ORDER, ARGS))
        self.assertEqual(result.status, "success")
        self.assertEqual(result.output["status"], "delivered")
        self.assertEqual(result.validated_arguments, {"order_id": "ORD-101"})
        self.assertEqual(result.effect_state, "not_applicable")
        self.assertTrue(result.handler_invoked)
        self.assertEqual(self.executor.execute(ToolCall("other", "unlisted", "{}")).status, "unknown_tool")

    def test_invalid_inputs_never_invoke_handler(self):
        handler = Mock()
        self.tracked(handler)
        cases = [
            ("{", "json_error"), ('{"order_id":"ORD-101","order_id":"ORD-202"}', "json_error"),
            ('{"order_id":NaN}', "json_error"), ('{"order_id":Infinity}', "json_error"),
            ('{"order_id":-Infinity}', "json_error"), ('{"order_id":1e600}', "json_error"),
            ('{"extra":{"qty":9e999}}', "json_error"), ("[]", "schema_error"),
            ("{}", "schema_error"), ('{"order_id":1}', "schema_error"),
            ('{"order_id":"ORD-101","extra":1}', "schema_error"), ('{"order_id":"bad"}', "schema_error"),
        ]
        for index, (args, status) in enumerate(cases):
            with self.subTest(args=args):
                result = self.executor.execute(ToolCall(f"c-{index}", "tracked", args))
                self.assertEqual(result.status, status)
                self.assertFalse(result.handler_invoked)
        not_in_range = self.executor.execute(ToolCall("quantity", "calculate_total", '{"unit_price_cents":1,"quantity":0}'))
        self.assertEqual(not_in_range.status, "schema_error")
        self.assertFalse(not_in_range.handler_invoked)
        handler.assert_not_called()

    def test_nested_nonfinite_input_is_rejected(self):
        with self.assertRaises(NonfiniteNumber):
            strict_json_loads('{"a":[1e999]}')

    def test_block_fail_closed_and_confirmation_is_not_authority(self):
        handler = Mock()
        self.tracked(handler, mutating=True)
        blocked = self.executor.execute(ToolCall("block", "tracked", ARGS))
        self.assertEqual(blocked.status, "blocked")
        injected = self.executor.execute(ToolCall("fake", "return_items",
                                                  '{"order_id":"ORD-101","quantity":1,"confirmed":true}'))
        self.assertEqual(injected.status, "schema_error")
        guard = Mock(side_effect=RuntimeError("guard credential"))
        closed = ToolExecutor(self.registry, guard=guard).execute(ToolCall("guard", "tracked", ARGS))
        self.assertEqual(closed.status, "guard_error")
        self.assertNotIn("credential", closed.error)
        implicit = ToolExecutor(self.registry, guard=lambda *_: 1).execute(ToolCall("n", "tracked", ARGS))
        self.assertEqual(implicit.status, "blocked")
        self.assertEqual(self.env.orders["ORD-101"]["returned"], 0)
        handler.assert_not_called()

    def test_approved_write_then_duplicate_and_conflict(self):
        isolated = ToolExecutor(self.registry, guard=lambda definition, _: definition.name == "return_items")
        call = ToolCall("write", "return_items", RETURN)
        first = isolated.execute(call)
        duplicate = isolated.execute(call)
        conflict = isolated.execute(ToolCall("write", "return_items", '{"order_id":"ORD-101","quantity":2}'))
        self.assertEqual((first.status, first.effect_state), ("success", "committed"))
        self.assertEqual((duplicate.status, duplicate.effect_state), ("duplicate_call", "committed"))
        self.assertEqual(conflict.status, "id_conflict")
        self.assertFalse(duplicate.handler_invoked)
        self.assertFalse(conflict.handler_invoked)
        self.assertEqual(self.env.orders["ORD-101"]["returned"], 1)

    def test_write_exception_is_unknown_and_never_replayed(self):
        def write(order_id):
            self.env.orders[order_id]["returned"] += 1
            raise RuntimeError("secret")

        self.tracked(write, mutating=True)
        executor = ToolExecutor(self.registry, guard=lambda *_: True)
        call = ToolCall("unknown-write", "tracked", ARGS)
        first = executor.execute(call)
        duplicate = executor.execute(call)
        self.assertEqual((first.status, first.effect_state), ("execution_error", "unknown"))
        self.assertTrue(first.handler_invoked)
        self.assertNotIn("secret", first.error)
        self.assertEqual((duplicate.status, duplicate.effect_state), ("duplicate_call", "unknown"))
        self.assertFalse(duplicate.handler_invoked)
        self.assertEqual(self.env.orders["ORD-101"]["returned"], 1)

    def test_business_and_output_failures_are_distinct(self):
        missing = self.executor.execute(ToolCall("missing", ORDER, '{"order_id":"ORD-999"}'))
        self.assertEqual((missing.status, missing.output["code"]), ("business_error", "order_not_found"))
        cases = [
            (object(), "unknown"),
            ({"value": float("inf")}, "unknown"),
            ({1: "not a JSON key"}, "unknown"),
            (ToolOutcome(object(), effect_state="committed"), "committed"),
        ]
        for output, effect in cases:
            with self.subTest(effect=effect):
                self.registry = ToolRegistry()
                self.tracked(lambda _: output, mutating=True)
                failed = ToolExecutor(self.registry, guard=lambda *_: True).execute(ToolCall("error", "tracked", ARGS))
                self.assertEqual((failed.status, failed.effect_state), ("result_error", effect))
                self.assertTrue(failed.handler_invoked)

    def test_batch_validates_all_ids_before_any_execution(self):
        handler = Mock()
        self.tracked(handler)
        good = ToolCall("same", "tracked", ARGS)
        for calls in ([good, good], [good, ToolCall(" ", "tracked", ARGS)],
                      [good, ToolCall("valid", "tracked", None)]):
            with self.subTest(calls=calls), self.assertRaises(ValueError):
                self.executor.execute_batch(calls)
        handler.assert_not_called()

    def test_protocol_matches_all_calls_even_if_rejected(self):
        calls = [ToolCall("read", ORDER, ARGS), ToolCall("write", "return_items", RETURN),
                 ToolCall("unknown", "other", "{}")]
        results = self.executor.execute_batch(calls)
        messages = build_tool_round(None, calls, results)
        self.assertIsNone(messages[0]["content"])
        self.assertEqual(messages[0]["tool_calls"][0]["function"]["arguments"], ARGS)
        self.assertEqual([msg["tool_call_id"] for msg in messages[1:]], ["read", "write", "unknown"])
        self.assertEqual([json.loads(msg["content"])["status"] for msg in messages[1:]],
                         ["success", "blocked", "unknown_tool"])
        self.assertNotIn("elapsed_seconds", json.loads(messages[1]["content"]))
        with self.assertRaises(ValueError):
            build_tool_round(None, calls, results[:1])
        with self.assertRaises(ValueError):
            build_tool_message(ToolResult("valid", ORDER, "success", True, "not_applicable",
                                         {"n": float("nan")}, None, 0))

    def test_tool_message_redacts_configured_key_and_keeps_protocol_id(self):
        result = ToolResult("id-101", ORDER, "success", True, "not_applicable",
                            {"shown": "contains test-secret", "test-secret": "private"}, None, 0)
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-secret"}):
            message = build_tool_message(result)
        self.assertEqual(message["tool_call_id"], "id-101")
        self.assertEqual(json.loads(message["content"])["output"], {"shown": "contains [REDACTED]"})


class ClientTests(unittest.TestCase):
    def complete(self, finish, ids):
        message = {"role": "assistant", "content": None, "tool_calls": [
            {"id": identifier, "type": "function", "function": {"name": ORDER, "arguments": ARGS}}
            for identifier in ids
        ]}
        return ChatCompletion.model_validate({
            "id": "resp", "object": "chat.completion", "created": 0, "model": "actual-model",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12},
        })

    def test_sdk_native_response_and_request_options(self):
        with (patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-test"}),
              patch("src.llm_client.OpenAI") as sdk):
            create = sdk.return_value.chat.completions.create
            client = LLMClient()
            schemas = MockRetail().registry().schemas()
            create.return_value = self.complete("tool_calls", ["call_1", "call_2"])
            result = client.chat([], tools=schemas, tool_choice="auto")
            self.assertEqual(create.call_args.kwargs["tool_choice"], "auto")
            self.assertEqual(create.call_args.kwargs["tools"], schemas)
            self.assertNotIn("response_format", create.call_args.kwargs)
            self.assertFalse(create.call_args.kwargs["stream"])
            self.assertEqual(create.call_args.kwargs["extra_body"], {"thinking": {"type": "disabled"}})
            self.assertEqual(sdk.call_args.kwargs["max_retries"], 0)
            self.assertIsNone(result["content"])
            self.assertEqual(result["tool_calls"][0], ToolCall("call_1", ORDER, ARGS))
            self.assertEqual(result["assistant_tool_message"]["tool_calls"][1]["id"], "call_2")
            self.assertEqual(result["model"], "actual-model")
            self.assertEqual(result["response_id"], "resp")
            self.assertEqual(result["usage"]["total_tokens"], 12)
            with self.assertRaises(ValueError):
                client.chat([], tools=schemas, json_mode=True)
            with self.assertRaises(ValueError):
                client.chat([], tool_choice="auto")
            self.assertEqual(create.call_count, 1)

    def test_reject_truncated_missing_and_duplicate_call_batches(self):
        with (patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-test"}),
              patch("src.llm_client.OpenAI") as sdk):
            create = sdk.return_value.chat.completions.create
            client = LLMClient()
            for finish, ids in [("length", ["one"]), ("tool_calls", ["one", "one"]),
                                ("tool_calls", []), ("tool_calls", [" "])]:
                create.return_value = self.complete(finish, ids)
                result = client.chat([], tools=MockRetail().registry().schemas())
                self.assertIsNone(result["assistant_tool_message"])
                self.assertIsNotNone(result["tool_protocol_error"])

    def test_structured_pipeline_does_not_accept_tool_output(self):
        client = Mock()
        client.chat.return_value = model_reply([ToolCall("one", ORDER, ARGS)], finish="stop", content="{}")
        attempt = StructuredOutputPipeline(client).attempt([])
        self.assertEqual(attempt.status, "unexpected_finish")
        self.assertIsNone(attempt.json_valid)


class ExperimentTests(unittest.TestCase):
    def test_e14_differentiates_schema_and_semantics_without_execution(self):
        client = Mock()
        client.chat.side_effect = [
            model_reply([ToolCall("one", ORDER, '{"order_id":"ORD-202"}')]),
            model_reply([ToolCall("product", "get_product_details", '{"product_id":"SKU-101"}')]),
            model_reply([ToolCall("price", "calculate_total", '{"unit_price_cents":2599,"quantity":3}')]),
            model_reply([ToolCall("a", ORDER, '{"order_id":"ORD-202"}'), ToolCall("b", ORDER, ARGS)]),
            model_reply(content="您好！", finish="stop"),
            model_reply(content="请提供订单号。", finish="stop"),
        ]
        records = []
        requests, cases = run_online("E14", client, model="mock", max_tokens=512, run_id="test",
                                     save=records.append, request_source="mock")
        summary = summarize_online("E14", requests, cases)
        self.assertEqual((summary["actual_api_requests"], summary["model_attempts"]), (0, 6))
        self.assertEqual(summary["tool_calls_processed"], 0)
        self.assertEqual(summary["selection_accuracy"]["count"], 6)
        self.assertEqual(summary["parameter_schema_rate"]["count"], 5)
        self.assertEqual(summary["parameter_semantic_rate"]["count"], 4)
        self.assertFalse(cases[0]["passed"])
        self.assertTrue(cases[3]["passed"])

    def test_e15_calls_followup_once_and_compares_with_tool_evidence(self):
        client = Mock()
        client.chat.side_effect = [
            model_reply([ToolCall("delivered", ORDER, ARGS)]),
            model_reply(content="ORD-101|pending", finish="stop"),
            model_reply([ToolCall("pending", ORDER, '{"order_id":"ORD-202"}')]),
            model_reply(content="ORD-202|pending", finish="stop"),
            model_reply([ToolCall("missing", ORDER, '{"order_id":"ORD-999"}')]),
            model_reply(content="ORD-999|order_not_found", finish="stop"),
            LLMRequestError("private detail", 0.2),
        ]
        requests, cases = run_online("E15", client, model="mock", max_tokens=512, run_id="test",
                                     save=lambda row: None, request_source="mock")
        self.assertEqual(client.chat.call_count, 7)
        self.assertEqual(client.chat.call_args_list[1].kwargs["tool_choice"], "none")
        self.assertEqual(client.chat.call_args_list[1].args[0][-1]["tool_call_id"], "delivered")
        self.assertEqual([row["passed"] for row in cases], [False, True, True, False])
        self.assertEqual(cases[2]["tool_results"][0]["status"], "business_error")
        self.assertNotIn("private detail", requests[-1]["error"])

    def test_e16_cases_include_unknown_write(self):
        rows = run_e16()
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(row["passed"] for row in rows))
        self.assertTrue(rows[-2]["environment_changed"])
        self.assertFalse(rows[-1]["environment_changed"])
        self.assertEqual(rows[-1]["tool_result"]["effect_state"], "unknown")


if __name__ == "__main__":
    unittest.main()
