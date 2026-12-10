import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from experiments import lesson02_chat
from experiments.lesson02_context import QUESTION, append_request_record, run_experiment
from src.conversation import ConversationManager
from src.llm_client import LLMRequestError


def response(content="answer", finish="stop", usage=None):
    return dict(content=content, finish_reason=finish, usage=usage,
                model="mock", response_id="test-id", elapsed_seconds=0.25)


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(model="mock")
        self.client.chat.return_value = response()
        self.manager = ConversationManager(self.client, "system")
        self.manager.create("a")
        self.manager.create("b")

    def test_first_and_second_requests_and_commit(self):
        row = self.manager.send("a", "first", 42)
        expected = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "first"},
        ]
        self.client.chat.assert_called_once_with(expected, max_tokens=42)
        self.assertTrue(row["context_committed"])
        self.assertEqual(self.manager.get_history("a"), [
            expected[1], {"role": "assistant", "content": "answer"},
        ])
        self.manager.send("a", "second")
        self.assertEqual(self.client.chat.call_args.args[0], [
            *expected, {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "second"},
        ])

    def test_isolation_and_clear(self):
        self.manager.send("a", "first")
        self.manager.send("b", "different")
        self.assertEqual(len(self.client.chat.call_args.args[0]), 2)
        self.manager.clear("a")
        self.assertEqual(self.manager.get_history("a"), [])
        self.assertEqual(self.manager.get_usage("a")["request_count"], 0)
        self.assertEqual(self.manager.get_history("b")[0]["content"], "different")
        self.assertEqual(self.manager.get_usage("b")["request_count"], 1)

    def test_failure_does_not_commit(self):
        self.manager.send("a", "first")
        history = self.manager.get_history("a")
        self.client.chat.side_effect = LLMRequestError("safe message", 0.5)
        row = self.manager.send("a", "fails")
        self.assertFalse(row["context_committed"])
        self.assertEqual(row["status"], "failed")
        self.assertIsNone(row["usage"])
        self.assertEqual(self.manager.get_history("a"), history)
        self.assertEqual(self.manager.get_usage("a")["elapsed_seconds"]["known_sum"], 0.75)

    def test_noncommittable_responses(self):
        for output, finish in [("partial", "length"), ("", "stop"),
                               ("  ", "stop"), (None, "stop"), ("other", "other")]:
            with self.subTest(output=output, finish=finish):
                self.client.chat.return_value = response(output, finish)
                row = self.manager.send("a", "test")
                self.assertEqual(row["status"], "success")
                self.assertFalse(row["context_committed"])
                self.assertEqual(self.manager.get_history("a"), [])

    def test_known_and_unknown_usage(self):
        self.client.chat.side_effect = [
            response(usage={"prompt_tokens": 9, "completion_tokens": 3,
                            "total_tokens": 12, "prompt_cache_hit_tokens": 0}),
            response("partial", "length", {"total_tokens": 7}),
            response(),
        ]
        first = self.manager.send("a", "one")
        first["usage"]["total_tokens"] = 999
        self.manager.send("a", "two")
        row = self.manager.send("a", "three")
        self.assertIsNone(row["usage"])
        totals = self.manager.get_usage("a")
        self.assertEqual(totals["total_tokens"], {"known_sum": 19, "unknown_requests": 1})
        self.assertEqual(totals["prompt_cache_hit_tokens"], {"known_sum": 0, "unknown_requests": 2})
        self.assertEqual(totals["prompt_cache_miss_tokens"], {"known_sum": None, "unknown_requests": 3})
        self.assertEqual(totals["unknown_usage_requests"], 1)
        self.assertEqual(totals["status_counts"], {"success": 3})
        self.assertEqual(totals["finish_reason_counts"], {"stop": 2, "length": 1})

    def test_message_copies(self):
        self.manager.send("a", "first")
        history = self.manager.get_history("a")
        history[0]["content"] = "changed"
        messages = self.manager.build_messages("a", "second")
        messages[1]["content"] = "also changed"
        self.assertEqual(self.manager.get_history("a")[0]["content"], "first")


class ExperimentTests(unittest.TestCase):
    def test_fixed_plans_and_isolation(self):
        def reply(messages, max_tokens):
            if messages[-1]["content"] != QUESTION:
                return response("已记住")
            order = next((msg["content"].split("：")[1] for msg in reversed(messages)
                          if msg["content"].startswith("请记住我的订单号：")), "UNKNOWN")
            return response(order, usage={"total_tokens": len(messages)})

        cases = {"E06": 6, "E07": 5, "E08": 4}
        for experiment, count in cases.items():
            with self.subTest(experiment=experiment):
                client = Mock(model="mock")
                client.chat.side_effect = reply
                saved = []
                rows = run_experiment(client, experiment, 512, saved.append)
                self.assertEqual(client.chat.call_count, count)
                self.assertEqual(saved, rows)
                self.assertEqual(len({row["run_id"] for row in rows}), 1)
                for row, call in zip(rows, client.chat.call_args_list):
                    self.assertEqual(row["messages"], call.args[0])
                if experiment == "E07":
                    self.assertEqual([len(row["messages"]) for row in rows], [2, 4, 6, 8, 10])
                    self.assertEqual(rows[-1]["run_cumulative_usage"]["total_tokens"]["known_sum"], 30)
                else:
                    self.assertTrue(all(row["evaluation"]["passed"] for row in rows))
                if experiment == "E06":
                    self.assertEqual([row["strategy"] for row in rows],
                                     ["no_history", "full_history", "full_history",
                                      "no_history", "no_history", "full_history"])

    def test_plan_continues_after_failure(self):
        client = Mock(model="mock")
        client.chat.side_effect = [LLMRequestError("safe", 1), *[response()] * 3]
        saved = []
        run_experiment(client, "E08", 512, saved.append)
        self.assertEqual(len(saved), 4)
        self.assertEqual(saved[0]["status"], "failed")
        self.assertFalse(saved[2]["evaluation"]["passed"])
        self.assertTrue(saved[2]["evaluation"]["messages_isolated"])


class ChatTests(unittest.TestCase):
    def test_commands_and_request_log(self):
        client = Mock(model="mock")
        client.chat.side_effect = [response(), response("partial", "length"),
                                   LLMRequestError("offline", 0.2)]
        inputs = ["  ", "first", "/switch b", "second test-secret", "/usage",
                  "/clear", "/switch default", "third", "/exit"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mock.jsonl"

            def write_mock(path, row, *, request_source):
                append_request_record(path, row, request_source="mock")

            with (patch.object(lesson02_chat, "RESULTS_FILE", path),
                  patch.object(lesson02_chat, "append_request_record", side_effect=write_mock),
                  patch.object(lesson02_chat, "LLMClient", return_value=client),
                  patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-secret"}),
                  patch("sys.argv", ["chat"]), patch("builtins.input", side_effect=inputs),
                  patch("builtins.print") as print_mock):
                self.assertEqual(lesson02_chat.main(), 0)
            log = path.read_text(encoding="utf-8")
        self.assertNotIn("test-secret", log)
        records = [json.loads(line) for line in log.splitlines()]
        self.assertTrue(all(row["request_source"] == "mock" for row in records))
        self.assertEqual([row["session_id"] for row in records], ["default", "b", "default"])
        self.assertEqual([row["context_committed"] for row in records], [True, False, False])
        self.assertEqual(records[-1]["status"], "failed")
        self.assertEqual(len(records[-1]["messages"]), 4)
        self.assertTrue(any("截断" in str(call) for call in print_mock.call_args_list))


if __name__ == "__main__":
    unittest.main()
