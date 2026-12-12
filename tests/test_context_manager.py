import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from experiments.lesson02_budget import calibrate, evaluate, prepare_e09, run_e09, summarize
from experiments.lesson02_cache import cache_prompts, run_cache
from src.context_manager import ContextConfig, ContextManager
from src.conversation import ConversationManager, usage_totals
from src.llm_client import LLMRequestError


class FixedCounter:
    def count_messages(self, messages):
        return 2 + sum(1 + len(message["content"]) for message in messages)

    def info(self):
        return {"name": "mock", "version": "1", "method": "character count"}


def turn(user, assistant):
    return [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]


def policy(input_budget, strategy="full_history", history_budget=512):
    config = ContextConfig(input_budget + 3, 2, 1, history_budget)
    return ContextManager(FixedCounter(), strategy, config)


class ContextTests(unittest.TestCase):
    def test_exact_and_one_over_input_budget(self):
        for budget, expected in ((6, True), (5, False)):
            with self.subTest(budget=budget):
                _, meta = policy(budget).build("s", [], "u")
                self.assertEqual(meta["estimated_input_tokens_after"], 6)
                self.assertIs(meta["within_budget"], expected)

    def test_required_over_budget_even_after_dropping_everything(self):
        messages, meta = policy(5, "sliding_window").build("s", turn("a", "b"), "u")
        self.assertEqual(len(messages), 2)
        self.assertEqual(meta["dropped_history_turns"], 1)
        self.assertFalse(meta["within_budget"])

    def test_drop_all_then_required_input_fits(self):
        messages, meta = policy(6, "sliding_window").build("s", turn("a", "b"), "u")
        self.assertEqual(len(messages), 2)
        self.assertTrue(meta["within_budget"])

    def test_zero_history_budget(self):
        _, meta = policy(100, "sliding_window", 0).build("s", turn("", ""), "u")
        self.assertEqual(meta["retained_history_turns"], 0)

    def test_config_validation(self):
        for args in [(0, 2, 1, 0), (3, 2, 1, 0), (5, 0, 1, 0),
                     (5, 2, -1, 0), (5, 2, 1, -1), (5, True, 1, 0), (5.0, 2, 1, 0)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                ContextConfig(*args)

    def test_contiguous_whole_turns_and_copies(self):
        history = turn("a", "b") + turn("c", "d") + turn("e", "f")
        messages, meta = policy(20, "sliding_window", 8).build("s", history, "u")
        self.assertEqual(messages[1:-1], history[2:])
        self.assertEqual(meta["dropped_history_turns"], 1)
        messages[1]["content"] = "changed"
        self.assertEqual(history[2]["content"], "c")

    def test_input_budget_checks_complete_accumulated_window(self):
        history = turn("a", "b") + turn("c", "d")
        _, meta = policy(10, "sliding_window").build("s", history, "u")
        self.assertEqual(meta["retained_history_turns"], 1)
        self.assertEqual(meta["estimated_input_tokens_after"], 10)

    def test_full_history_never_switches(self):
        history = turn("a", "b")
        messages, meta = policy(6, history_budget=0).build("s", history, "u")
        self.assertEqual(messages[1:-1], history)
        self.assertEqual(meta["strategy"], "full_history")
        self.assertFalse(meta["within_budget"])

    def test_rejection_vs_api_failure_and_reservation(self):
        client = Mock(model="mock")
        client.chat.side_effect = LLMRequestError("failed", 0.3)
        manager = ConversationManager(client, "s", policy(10))
        history = turn("a", "b")
        manager.create("session", history)
        rejected = manager.send("session", "u", max_tokens=3)
        self.assertEqual(rejected["status"], "budget_rejected")
        self.assertFalse(rejected["api_called"])
        self.assertEqual(rejected["context"]["input_budget"], 9)
        self.assertIsNone(rejected["usage"])
        client.chat.assert_not_called()
        failed = manager.send("session", "u")
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed["api_called"])
        self.assertEqual(client.chat.call_args.kwargs["max_tokens"], 2)
        totals = manager.get_usage("session")
        self.assertEqual(totals["local_rejections"], 1)
        self.assertEqual(totals["request_count"], 1)
        self.assertEqual(totals["unknown_usage_requests"], 1)
        self.assertEqual(usage_totals([rejected, failed]), totals)
        self.assertEqual(manager.get_history("session"), history)

    def test_trimming_does_not_lose_history_or_usage(self):
        client = Mock(model="mock")
        client.chat.return_value = dict(content="a", model="mock", response_id="r",
                                        finish_reason="stop", usage={"prompt_tokens": 5},
                                        elapsed_seconds=0.1)
        manager = ConversationManager(client, "s", policy(6, "sliding_window"))
        manager.create("session")
        manager.send("session", "u")
        second = manager.send("session", "u")
        self.assertEqual(second["context"]["dropped_history_turns"], 1)
        self.assertEqual(manager.get_history("session"), turn("u", "a") * 2)
        self.assertEqual(manager.get_usage("session")["prompt_tokens"]["known_sum"], 10)


class ExperimentTests(unittest.TestCase):
    def test_e11_filters_data_and_computes_direction(self):
        message = [{"role": "user", "content": "abc"}]
        row = dict(request_source="api", messages=message, usage={"prompt_tokens": 8})
        inputs = [row, dict(row, request_source="mock"), dict(row, api_called=False),
                  dict(row, usage=None), dict(row, usage={"prompt_tokens": 4})]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "lesson02_chat.jsonl"
            path.write_text("\n".join(map(json.dumps, inputs)), encoding="utf-8")
            report = calibrate([path], FixedCounter(), safety_margin=1)
        self.assertEqual(report["sample_count"], 2)
        self.assertEqual(report["exclusions"]["missing_usage"], 1)
        self.assertEqual(report["exclusions"]["non_api"], 2)
        self.assertEqual(report["mean_absolute_error"], 2)
        self.assertEqual(report["mean_absolute_percentage_error"], 37.5)
        self.assertEqual(report["underestimate_count"], 1)
        self.assertFalse(report["margin_covers_observed_underestimate"])

    def test_e09_schedule_summary_and_evaluation(self):
        config = ContextConfig(12000, 512, 128, 900)
        plan = prepare_e09(FixedCounter(), config)
        client = Mock(model="mock")
        client.chat.return_value = dict(content="UNKNOWN|UNKNOWN", model="mock", response_id="r",
                                        finish_reason="stop", usage=None, elapsed_seconds=0.0)
        saved = []
        rows = run_e09(client, plan, "run", saved.append)
        self.assertEqual(client.chat.call_count, 12)
        self.assertEqual(rows, saved)
        self.assertEqual([r["strategy"] for r in rows[:4]],
                         ["full_history", "sliding_window", "sliding_window", "full_history"])
        summary = summarize(rows)
        self.assertEqual(summary["early/sliding_window"]["metrics"]["missing_info_refusal"],
                         {"true": 3, "evaluated": 3})
        self.assertEqual(summary["recent/sliding_window"]["metrics"]["missing_info_refusal"]["evaluated"], 0)
        record = dict(status="success", messages=[], output="ORD-7101|保留赠品", finish_reason="stop")
        self.assertTrue(evaluate(record, "ORD-7101", "保留赠品")["fabrication"])

    def test_e05_patterns_and_request_timing(self):
        prompts = cache_prompts()
        self.assertEqual(len(set(prompts["long_repeat"])), 1)
        self.assertEqual(len(set(prompts["fixed_prefix"])), 3)
        self.assertEqual(len({s.split("号样本。")[1] for s in prompts["fixed_suffix"]}), 1)
        manager = Mock()
        manager.send.side_effect = lambda _, __: dict(status="success", output="OK", finish_reason="stop")
        saved = []
        ticks = iter(range(12))
        run_cache(manager, prompts, "run", saved.append, clock=lambda: next(ticks))
        self.assertEqual(len(saved), 12)
        self.assertEqual([row["request_order"] for row in saved if row["first_in_group"]], [1, 4, 7, 10])
        self.assertIsNone(saved[0]["start_interval_seconds"])
        self.assertEqual(saved[-1]["start_interval_seconds"], 1)
        self.assertTrue(all(row["evaluation"]["output_correct"] for row in saved))


if __name__ == "__main__":
    unittest.main()
