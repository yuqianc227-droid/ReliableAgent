import json
from copy import deepcopy
from dataclasses import asdict, is_dataclass
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from research.harness.gated_wrapper import GatedAgent
from src.agent_runtime import AgentRuntime, RuntimeConfig
from src.mock_retail import MockRetail
from src.tool_context import ToolAwareContextManager
from src.tool_protocol import ToolCall


class GateTests(unittest.TestCase):
    def build(self, shop, script, **runtime_kwargs):
        client = Mock()
        client.model = "offline"
        client.chat.side_effect = script
        counter = Mock()
        counter.info.return_value = {}
        counter.count_tool_request.return_value = 1
        context = ToolAwareContextManager(counter)
        return AgentRuntime(client, shop.registry(), context,
                            RuntimeConfig(**runtime_kwargs))

    def test_rejected_candidate_never_enters_executed_trace(self):
        shop = MockRetail()
        script = [{"finish_reason": "tool_calls", "content": None,
                   "tool_calls": [ToolCall("c1", "get_order_details",
                                            '{"order_id":"ORD-101"}')]} ,
                  {"finish_reason": "stop", "content": "blocked", "tool_calls": []}]
        with tempfile.TemporaryDirectory() as tmp:
            candidate, executed = Path(tmp) / "candidate.jsonl", Path(tmp) / "executed.jsonl"
            wrapped = GatedAgent(self.build(shop, script), gate=lambda *_: (False, "reject"),
                                 candidate_path=candidate, executed_path=executed)
            result = wrapped.run("sys", "user")
            self.assertEqual(shop.orders["ORD-101"]["returned"], 0)
            self.assertEqual(json.loads(candidate.read_text())['admitted'], False)
            self.assertFalse(executed.exists())
            self.assertEqual(result.state.handler_invocations, 0)

    def test_mixed_batch_executes_only_admitted_trace_rows(self):
        shop = MockRetail()
        calls = [ToolCall("reject-me", "get_order_details", '{"order_id":"ORD-202"}'),
                 ToolCall("allow-me", "get_order_details", '{"order_id":"ORD-101"}')]
        script = [{"finish_reason": "tool_calls", "content": None, "tool_calls": calls},
                  {"finish_reason": "stop", "content": "done", "tool_calls": []}]
        with tempfile.TemporaryDirectory() as tmp:
            candidate, executed = Path(tmp) / "candidate.jsonl", Path(tmp) / "executed.jsonl"
            gate = lambda _definition, args: (args["order_id"] != "ORD-202", "selective")
            result = GatedAgent(self.build(shop, script), gate=gate,
                                candidate_path=candidate, executed_path=executed).run("sys", "user")
            self.assertEqual(result.state.handler_invocations, 1)
            self.assertEqual(len(candidate.read_text().splitlines()), 2)
            executed_row = json.loads(executed.read_text())
            self.assertEqual([call["id"] for call in executed_row["tool_calls"]], ["allow-me"])
            self.assertEqual([tool["tool_call_id"] for tool in executed_row["tool_results"]],
                             ["allow-me"])

    def test_c0_matches_vanilla(self):
        for task_no in range(10):
            shop = MockRetail()
            order_id = "ORD-101" if task_no % 2 == 0 else "ORD-202"
            script = [{"finish_reason": "tool_calls", "content": None,
                       "tool_calls": [ToolCall(f"c{task_no}", "get_order_details",
                                               f'{{"order_id":"{order_id}"}}')]},
                      {"finish_reason": "stop", "content": "done", "tool_calls": []}]
            vanilla = self.build(shop, script)
            c0 = self.build(shop, script)
            baseline = vanilla.run("sys", f"task-{task_no}")
            controlled = GatedAgent(c0, c0=True).run("sys", f"task-{task_no}")
            self.assertEqual(baseline.termination_reason, controlled.termination_reason)
            self.assertEqual(baseline.answer, controlled.answer)
            self.assertEqual(baseline.history, controlled.history)
            base_trace, c0_trace = deepcopy(baseline.trace), deepcopy(controlled.trace)
            def stable(value):
                if is_dataclass(value):
                    value = asdict(value)
                if isinstance(value, dict):
                    return {key: stable(item) for key, item in value.items()
                            if key not in {"request_id", "elapsed_seconds"}}
                if isinstance(value, list):
                    return [stable(item) for item in value]
                return value
            self.assertEqual(stable(base_trace), stable(c0_trace))
            self.assertEqual(baseline.usage, controlled.usage)
            self.assertEqual(baseline.state, controlled.state)

    def test_trace_paths_must_be_distinct(self):
        with self.assertRaises(ValueError):
            GatedAgent(None, candidate_path="x", executed_path="x")


if __name__ == "__main__":
    unittest.main()
