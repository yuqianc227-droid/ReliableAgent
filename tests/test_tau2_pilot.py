"""Milestone 1 regressions: cost admission, isolation, and resumable replay data."""

from decimal import Decimal
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from research.adapters.pilot_budget import BudgetStop, PilotBudget
from research.adapters.provider_config import PROVIDERS, provider_from_config
from research.adapters.mcpmark_adapter import split_messages, select_tasks
from research.adapters.tau2_adapter import MODEL, MODEL_ARGS, select_dev, split_trajectory


class PilotBudgetTests(unittest.TestCase):
    def test_admission_and_resume_use_persisted_charges(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "budget.json"
            args = {"model": MODEL, **MODEL_ARGS, "tools": [{"z": 1, "a": {"z": 2, "a": 3}}]}
            client = Mock(return_value=SimpleNamespace(usage=SimpleNamespace(
                prompt_tokens=100_000, completion_tokens=100)))
            budget = PilotBudget(path, Decimal("2.2"), MODEL_ARGS["max_tokens"])
            budget.wrap(client)(**args)
            self.assertEqual(list(client.call_args.kwargs["tools"][0]), ["a", "z"])
            self.assertEqual(list(client.call_args.kwargs["tools"][0]["a"]), ["a", "z"])
            resumed = PilotBudget(path, Decimal("2.2"), MODEL_ARGS["max_tokens"])
            self.assertEqual(resumed.spent, 200_800)
            with self.assertRaises(BudgetStop):
                resumed.wrap(client)(**args)
            client.assert_called_once()

    def test_uncertain_request_retains_entire_reservation(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "budget.json"
            budget = PilotBudget(path, Decimal("3"), MODEL_ARGS["max_tokens"])
            client = Mock(side_effect=TimeoutError)
            with self.assertRaises(TimeoutError):
                budget.wrap(client)(model=MODEL, **MODEL_ARGS)
            self.assertEqual(json.loads(path.read_text())[0]["status"], "unknown")
            resumed = PilotBudget(path, Decimal("3"), MODEL_ARGS["max_tokens"])
            self.assertEqual(resumed.spent, budget.reservation)
            with self.assertRaises(BudgetStop):
                resumed.wrap(client)(model=MODEL, **MODEL_ARGS)
            client.assert_called_once()

    def test_missing_usage_is_fail_closed(self):
        with TemporaryDirectory() as folder:
            budget = PilotBudget(Path(folder) / "budget.json", Decimal("3"), 4096)
            with self.assertRaises(BudgetStop):
                budget.wrap(Mock(return_value=SimpleNamespace(usage=None)))(model=MODEL, **MODEL_ARGS)
            self.assertEqual(budget.spent, budget.reservation)

    def test_async_admission_stops_before_a_second_request(self):
        with TemporaryDirectory() as folder:
            budget = PilotBudget(Path(folder) / "budget.json", Decimal("2.2"), 4096)
            client = AsyncMock(return_value=SimpleNamespace(usage=SimpleNamespace(
                prompt_tokens=100_000, completion_tokens=100)))
            wrapped = budget.wrap_async(client)
            asyncio.run(wrapped(model=MODEL, **MODEL_ARGS))
            with self.assertRaises(BudgetStop):
                asyncio.run(wrapped(model=MODEL, **MODEL_ARGS))
            client.assert_awaited_once()

    def test_gateway_request_uses_its_own_key_and_fixed_endpoint(self):
        provider = PROVIDERS["gpuhome"]
        with TemporaryDirectory() as folder, patch.dict(os.environ, {
            "GPUHOME_API_KEY": "gateway-placeholder", "DEEPSEEK_API_KEY": "official-placeholder",
        }):
            budget = PilotBudget(Path(folder) / "budget.json", Decimal("3"), 4096, provider.name)
            client = Mock(return_value=SimpleNamespace(usage=SimpleNamespace(
                prompt_tokens=100, completion_tokens=10)))
            budget.wrap(client)(model=provider.model, **MODEL_ARGS, api_key="wrong-placeholder")
            actual = client.call_args.kwargs
            self.assertEqual(actual["api_key"], "gateway-placeholder")
            self.assertEqual(actual["base_url"], provider.base_url)
            self.assertEqual(actual["extra_body"]["thinking"], {"type": "disabled"})
            self.assertNotIn("thinking", actual)
            self.assertEqual(actual["max_retries"], 0)
            self.assertEqual(budget.spent, 47)
            self.assertNotIn("placeholder", budget.path.read_text())

    def test_gateway_rejects_wrong_endpoint_before_spending(self):
        provider = PROVIDERS["gpuhome"]
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"GPUHOME_API_KEY": "test"}):
            budget = PilotBudget(Path(folder) / "budget.json", Decimal("3"), 4096, provider.name)
            client = Mock()
            with self.assertRaises(BudgetStop):
                budget.wrap(client)(model=provider.model, **MODEL_ARGS, base_url="https://api.deepseek.com")
            client.assert_not_called()
            self.assertEqual(budget.spent, 0)

    def test_budget_accepts_smaller_bounded_output_limit(self):
        provider = PROVIDERS["gpuhome"]
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"GPUHOME_API_KEY": "test"}):
            budget = PilotBudget(Path(folder) / "budget.json", Decimal("3"), 4096, provider.name)
            client = Mock(return_value=SimpleNamespace(usage=SimpleNamespace(
                prompt_tokens=100, completion_tokens=10)))
            kwargs = {**MODEL_ARGS, "max_tokens": 1024}
            budget.wrap(client)(model=provider.model, **kwargs)
            self.assertEqual(budget.spent, PilotBudget.cost(100, 10, provider.pricing))
            self.assertEqual(budget.reservation, PilotBudget.cost(1_048_576, 4096, provider.pricing))

    def test_gateway_does_not_fall_back_to_official_key(self):
        provider = PROVIDERS["gpuhome"]
        with TemporaryDirectory() as folder, patch.dict(os.environ, {
            "GPUHOME_API_KEY": "", "DEEPSEEK_API_KEY": "official-placeholder",
        }):
            budget = PilotBudget(Path(folder) / "budget.json", Decimal("3"), 4096, provider.name)
            client = AsyncMock()
            with self.assertRaises(BudgetStop):
                asyncio.run(budget.wrap_async(client)(model=provider.model, **MODEL_ARGS))
            client.assert_not_awaited()
            self.assertEqual(budget.spent, 0)

    def test_provider_manifest_rejects_changed_model_or_route(self):
        gateway = PROVIDERS["gpuhome"]
        self.assertEqual(provider_from_config(gateway.manifest()), gateway)
        self.assertEqual(provider_from_config(PROVIDERS["deepseek"].manifest()).name, "deepseek")
        with self.assertRaises(ValueError):
            provider_from_config({**gateway.manifest(), "model": MODEL})
        with self.assertRaises(ValueError):
            provider_from_config({**gateway.manifest(), "base_url": "https://api.deepseek.com"})


class PilotIsolationTests(unittest.TestCase):
    def test_airline_pilot_is_fixed_train_prefix(self):
        manifest = select_dev("airline", 10)
        self.assertEqual((manifest["train_count"], manifest["held_out_count"]), (30, 20))
        self.assertEqual(manifest["task_ids"], manifest["dev_ids"][:10])
        self.assertEqual(len(manifest["dev_ids"]), 20)
        with self.assertRaises(ValueError):
            select_dev("airline", 21)

    def test_unmatched_candidate_cannot_enter_executed_messages(self):
        messages = [{"role": "assistant", "content": None, "turn_idx": 3,
                     "tool_calls": [{"id": "accepted"}, {"id": "draft"}],
                     "raw_data": {"tool_calls": ["accepted", "draft"]}},
                    {"role": "tool", "id": "accepted", "error": False}]
        executed, candidates = split_trajectory(messages)
        self.assertNotIn("draft", json.dumps(executed))
        self.assertEqual(candidates[0]["tool_calls"], [{"id": "draft"}])

    def test_orphan_tool_reply_is_rejected(self):
        with self.assertRaises(ValueError):
            split_trajectory([{"role": "tool", "id": "orphan"}])

    def test_mcpmark_sdk_outputs_keep_unmatched_drafts_out_of_execution(self):
        messages = [{"type": "function_call", "call_id": "done"},
                    {"type": "function_call", "call_id": "draft"},
                    {"type": "function_call_output", "call_id": "done"}]
        executed, candidates = split_messages(messages)
        self.assertNotIn("draft", json.dumps(executed))
        self.assertEqual(candidates, [messages[1]])

    def test_mcpmark_local_dev_uses_only_frozen_prefix(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for index in range(30):
                path = root / "category" / f"task-{index:02}"
                path.mkdir(parents=True)
                (path / "description.md").touch()
                (path / "verify.py").touch()
            manifest = select_tasks(root, 10)
            self.assertEqual(manifest["held_out_count"], 10)
            self.assertEqual(manifest["task_ids"], manifest["dev_ids"][:10])
            self.assertEqual(len(manifest["dev_ids"]), 20)


if __name__ == "__main__":
    unittest.main()
