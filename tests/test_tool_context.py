from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from experiments.lesson05_offline import order, run_e18
from src.context_manager import ContextConfig
from src.mock_retail import MockRetail
from src.token_counter import TokenCounter
from src.tool_context import ToolAwareContextManager
from src.tool_execution import ToolExecutor
from src.tool_protocol import build_tool_round


class ToolContextTests(unittest.TestCase):
    def setUp(self):
        # Inspect the actual serialized text without loading a local BPE file.
        self.counter = Mock(spec=TokenCounter)
        self.counter.count_text.side_effect = len
        self.counter.count_tool_request.side_effect = lambda m, t: TokenCounter.count_tool_request(
            self.counter, m, t)
        self.counter.info.return_value = {}
        self.base = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
        self.executor = ToolExecutor(MockRetail().registry())

    def block(self, cid):
        call = order(cid)
        return build_tool_round(None, [call], [self.executor.execute(call)])

    def test_e18(self):
        rows = list(run_e18(self.counter))
        self.assertEqual(len(rows), 7)
        for row in rows:
            self.assertTrue(row["passed"], row["case_id"])

    def test_estimator_includes_full_payload(self):
        history = self.base + self.block("a")
        tools = self.executor.registry.schemas()
        self.counter.count_tool_request(history, tools)
        payload = json.loads(self.counter.count_text.call_args.args[0])
        self.assertEqual(payload, {"messages": history, "tools": tools, "tool_choice": "auto"})

    def test_contiguous_suffix_and_detached_snapshot(self):
        a, b, c = [self.block(cid) for cid in "abc"]
        history = self.base + a + b + c
        original = deepcopy(history)
        count = self.counter.count_tool_request
        allowance = count(self.base+b+c, []) - count(self.base+c, [])
        context = ToolAwareContextManager(self.counter, "block_sliding_window",
                                          ContextConfig(history_budget=allowance))
        messages, meta = context.build(history, [])
        self.assertEqual(messages, self.base + b + c)
        self.assertEqual(meta["dropped_blocks"], 1)
        messages[2]["tool_calls"][0]["id"] = "changed"
        self.assertEqual(history, original)

    def test_malformed_old_block_rejected_before_trimming(self):
        history = self.base + self.block("a") + self.block("b")
        history[3]["tool_call_id"] = "wrong"
        context = ToolAwareContextManager(self.counter, "block_sliding_window",
                                          ContextConfig(history_budget=0))
        with self.assertRaises(ValueError):
            context.build(history, [])
