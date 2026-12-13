import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from experiments import lesson03_structured
from experiments.lesson03_structured import CASES, FIELDS, build_messages, run_e13, summarize
from src.llm_client import LLMClient, LLMRequestError
from src.structured_output import StructuredOutputPipeline


MESSAGES = build_messages("想退货")
VALID = dict(operation="return_items", order_id="A-1", quantity=2, preserve_gifts=False)


def reply(output, *, finish="stop", usage=None):
    return dict(content=output, finish_reason=finish, model="mock",
                response_id="mock-id", usage=usage, elapsed_seconds=0.2)


class ClientTests(unittest.TestCase):
    def test_json_mode_only_when_enabled_and_old_request_identical(self):
        response = SimpleNamespace(choices=[], model="mock", id="response",
                                   model_dump=lambda **_: {"usage": {"total_tokens": 3}})
        with (patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline-test"}),
              patch("src.llm_client.OpenAI") as sdk):
            create = sdk.return_value.chat.completions.create
            create.return_value = response
            client = LLMClient()
            old = client.chat(MESSAGES, 100)
            default_kwargs = create.call_args.kwargs
            explicit_off = client.chat(MESSAGES, 100, json_mode=False)
            self.assertEqual(create.call_args.kwargs, default_kwargs)
            enabled = client.chat(MESSAGES, 100, json_mode=True)
            self.assertEqual(create.call_args.kwargs,
                             {**default_kwargs, "response_format": {"type": "json_object"}})
            self.assertEqual(default_kwargs, {
                "model": "deepseek-flash", "messages": MESSAGES, "max_tokens": 100,
                "stream": False, "extra_body": {"thinking": {"type": "disabled"}},
            })
            self.assertEqual(sdk.call_args.kwargs["max_retries"], 0)
            for actual in (old, explicit_off, enabled):
                self.assertEqual(set(actual), {"content", "model", "response_id", "finish_reason",
                                               "elapsed_seconds", "usage", "raw_response"})


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.pipeline = StructuredOutputPipeline(self.client)

    def validate(self, output, *, finish="stop"):
        self.client.chat.return_value = reply(output, finish=finish)
        return self.pipeline.attempt(MESSAGES)

    def test_valid_and_explicit_nulls(self):
        for fields in (VALID, dict(operation="unknown", order_id=None, quantity=None, preserve_gifts=None)):
            with self.subTest(fields=fields):
                result = self.validate(json.dumps(fields))
                self.assertEqual(result.status, "schema_valid")
                self.assertTrue(result.json_valid)
                self.assertTrue(result.schema_valid)
                self.assertEqual(result.intent.model_dump(), fields)

    def test_strict_types_and_quantity_bounds(self):
        for key, value in (("quantity", True), ("quantity", "2"), ("quantity", 2.0),
                           ("quantity", -1), ("quantity", 0), ("preserve_gifts", 1),
                           ("preserve_gifts", "false"), ("order_id", 12)):
            with self.subTest(key=key, value=value):
                result = self.validate(json.dumps({**VALID, key: value}))
                self.assertEqual(result.status, "schema_error")
                self.assertTrue(result.json_valid)
                self.assertFalse(result.schema_valid)

    def test_missing_extra_operation_and_empty_order_id(self):
        for field in VALID:
            with self.subTest(missing=field):
                obj = {k: v for k, v in VALID.items() if k != field}
                self.assertEqual(self.validate(json.dumps(obj)).status, "schema_error")
        for updates in ({"operation": "refund"}, {"tracking": "extra"}, {"order_id": "\t\n"}):
            with self.subTest(updates=updates):
                self.assertEqual(self.validate(json.dumps({**VALID, **updates})).status, "schema_error")
        self.assertEqual(self.validate(json.dumps({**VALID, "order_id": " A "})).intent.order_id, " A ")

    def test_root_types_are_schema_errors_after_json_parses(self):
        for output in ("[]", "null", "1", '"abc"'):
            with self.subTest(output=output):
                result = self.validate(output)
                self.assertTrue(result.json_valid)
                self.assertFalse(result.schema_valid)

    def test_illegal_syntax_duplicates_and_nonstandard_constants(self):
        for output in ("{", "```json\n{}\n```", '{"a":1,"a":2}', '{"extra":{"a":1,"a":2}}',
                       '{"a":NaN}', '{"a":Infinity}', '{"a":-Infinity}', '{"a":"x\ny"}'):
            with self.subTest(output=output):
                result = self.validate(output)
                self.assertEqual(result.status, "json_error")
                self.assertFalse(result.json_valid)
                self.assertIsNone(result.schema_valid)

    def test_empty_truncation_unexpected_finish_and_content_type(self):
        for output, finish, expected in [
            (" ", "stop", "empty_response"), (None, "stop", "empty_response"),
            ("{", "length", "truncated"), ("{}", None, "unexpected_finish"),
            ("{}", "content_filter", "unexpected_finish"), ([], "stop", "invalid_content"),
        ]:
            with self.subTest(expected=expected):
                result = self.validate(output, finish=finish)
                self.assertEqual(result.status, expected)
                self.assertIsNone(result.json_valid)

    def test_repair_success_preserves_original_and_sanitizes_error(self):
        original = json.dumps({**VALID, "private-example": "untrusted-value", "quantity": False})
        self.client.chat.side_effect = [reply(original, usage={"total_tokens": 10}),
                                        reply(json.dumps(VALID), usage={"total_tokens": 12})]
        attempts = self.pipeline.run(MESSAGES, allow_repair=True, json_mode=True, max_tokens=50)
        self.assertEqual([attempt.status for attempt in attempts], ["schema_error", "schema_valid"])
        self.assertEqual(attempts[0].output, original)
        self.assertEqual([a.usage["total_tokens"] for a in attempts], [10, 12])
        self.assertEqual([a.elapsed_seconds for a in attempts], [0.2, 0.2])
        repair_call = self.client.chat.call_args
        self.assertEqual(repair_call.args[0][:-1], MESSAGES)
        prompt = repair_call.args[0][-1]["content"]
        self.assertIn("quantity: int_type", prompt)
        self.assertIn("object: extra_forbidden", prompt)
        self.assertNotIn("private-example", prompt)
        self.assertNotIn("untrusted-value", prompt)
        self.assertEqual(repair_call.kwargs, {"max_tokens": 50, "json_mode": True})

    def test_repair_fails_once_and_stops(self):
        self.client.chat.side_effect = [reply(" "), reply("{"), AssertionError("unexpected third call")]
        attempts = self.pipeline.run(MESSAGES, allow_repair=True)
        self.assertEqual([a.status for a in attempts], ["empty_response", "json_error"])
        self.assertEqual(self.client.chat.call_count, 2)

    def test_api_failure_and_truncation_are_not_repaired(self):
        self.client.chat.side_effect = [LLMRequestError("secret internal detail", 0.3), reply("{", finish="length")]
        failed, = self.pipeline.run(MESSAGES, allow_repair=True)
        truncated, = self.pipeline.run(MESSAGES, allow_repair=True)
        self.assertEqual(failed.status, "api_error")
        self.assertFalse(failed.api_success)
        self.assertEqual(failed.elapsed_seconds, 0.3)
        self.assertNotIn("secret", str(failed.errors))
        self.assertEqual(truncated.status, "truncated")
        self.assertEqual(self.client.chat.call_count, 2)

    def test_repair_disabled(self):
        self.client.chat.return_value = reply("{")
        result, = self.pipeline.run(MESSAGES)
        self.assertEqual(result.status, "json_error")
        self.client.chat.assert_called_once()


class ExperimentTests(unittest.TestCase):
    def test_group_sharing_evaluation_and_unknown_cost(self):
        answers = {request: (case_id, expected) for case_id, request, expected in CASES}
        client = Mock()
        options = []

        def respond(messages, *, max_tokens, json_mode):
            case_id, expected = answers[messages[1]["content"]]
            options.append((case_id, json_mode, len(messages)))
            obj = dict(zip(FIELDS, expected))
            if case_id == "return-complete" and json_mode and len(messages) == 2:
                return reply("{")
            if case_id == "lookup" and not json_mode:
                obj["order_id"] = "WRONG"
            if case_id == "exchange" and not json_mode:
                raise LLMRequestError("offline", 0.1)
            return reply(json.dumps(obj), usage={"prompt_tokens": 5, "total_tokens": 7})

        client.chat.side_effect = respond
        saved = []
        attempts, paths = run_e13(StructuredOutputPipeline(client), model="mock", max_tokens=512,
                                  run_id="test", save=saved.append, request_source="mock")
        self.assertEqual(client.chat.call_count, 17)
        self.assertEqual([item[1] for item in options[:5]], [False, True, True, True, False])
        self.assertEqual(len(paths), 24)
        c = paths[2]
        self.assertEqual(c["initial_attempt_id"], paths[1]["final_attempt_id"])
        self.assertEqual(attempts[c["repair_attempt_id"]]["initial_attempt_id"], c["initial_attempt_id"])
        self.assertEqual(sum(row["request_source"] == "mock" for row in saved), 17)
        report = summarize(attempts, paths)
        self.assertEqual(report["unique_attempts"], 17)
        self.assertEqual(report["unique_api_requests"], 0)
        a, b, c = (report["strategies"][group] for group in "ABC")
        self.assertEqual(a["task_success"]["count"], 6)
        self.assertEqual(a["task_success"]["denominator"], 8)
        self.assertEqual(a["semantic_error_given_schema_valid"], {"count": 1, "denominator": 7, "rate": 1/7})
        self.assertEqual(b["task_success"]["count"], 7)
        self.assertEqual(c["task_success"]["count"], 8)
        self.assertEqual(c["repairs_triggered"], 1)
        self.assertEqual(c["repair_task_recovery"]["rate"], 1)
        self.assertEqual(c["logical_path_consumption"]["request_count"], 9)
        self.assertEqual(c["logical_path_consumption"]["unknown_usage_requests"], 1)

    def test_no_errors_means_no_additional_attempts(self):
        client = Mock()
        client.chat.return_value = reply(json.dumps(VALID))
        attempts, paths = run_e13(StructuredOutputPipeline(client), model="mock", max_tokens=512,
                                  run_id="test", save=lambda row: None, request_source="mock")
        self.assertEqual(len(attempts), 16)
        result = summarize(attempts, paths)["strategies"]["C"]
        self.assertEqual(result["repairs_triggered"], 0)
        self.assertIsNone(result["repair_schema_recovery"]["rate"])

    def test_attempt_and_path_logs_append_and_redact(self):
        client = Mock()
        client.chat.return_value = reply(json.dumps({**VALID, "order_id": "test-secret"}))
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-secret"}):
            path = Path(folder) / "mock.jsonl"
            path.write_text('{"sentinel": true}\n', encoding="utf-8")

            def save(row):
                lesson03_structured.append_request_record(path, row, request_source=row["request_source"])

            run_e13(StructuredOutputPipeline(client), model="mock", max_tokens=512,
                    run_id="test", save=save, request_source="mock")
            content = path.read_text(encoding="utf-8")
        self.assertNotIn("test-secret", content)
        records = [json.loads(line) for line in content.splitlines()]
        self.assertEqual(records[0], {"sentinel": True})
        self.assertEqual(sum(row.get("request_source") == "mock" for row in records), 16)
        self.assertEqual(sum(row.get("request_source") == "offline" for row in records), 24)
