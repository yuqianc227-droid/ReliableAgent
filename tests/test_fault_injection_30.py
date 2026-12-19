"""Deterministic fail-closed gate fault matrix (30 independently named cases)."""
import unittest
from unittest.mock import Mock

from research.harness.gated_wrapper import GatedAgent
from src.agent_runtime import AgentRuntime
from src.mock_retail import MockRetail
from src.tool_context import ToolAwareContextManager
from src.tool_protocol import ToolCall


class GateFaultInjectionTests(unittest.TestCase):
    def make_runtime(self, shop):
        client = Mock()
        client.model = "offline"
        client.chat.side_effect = [
            {"finish_reason": "tool_calls", "content": None,
             "tool_calls": [ToolCall("fault-1", "get_order_details",
                                     '{"order_id":"ORD-101"}')]},
            {"finish_reason": "stop", "content": "denied", "tool_calls": []},
        ]
        counter = Mock()
        counter.info.return_value = {}
        counter.count_tool_request.return_value = 1
        return AgentRuntime(client, shop.registry(), ToolAwareContextManager(counter))

    def test_30_gate_faults_fail_closed(self):
        for case in range(30):
            with self.subTest(fault_case=case):
                shop = MockRetail()
                runtime = self.make_runtime(shop)
                if case % 3 == 0:
                    def faulty(*_args, **_kwargs):
                        raise RuntimeError(f"injected-{case}")
                    gate = faulty
                elif case % 3 == 1:
                    gate = lambda *_args, **_kwargs: (False, f"reject-{case}")
                else:
                    gate = lambda *_args, **_kwargs: False
                wrapped = GatedAgent(runtime, gate=gate)
                result = wrapped.run("sys", "user")
                self.assertEqual(result.state.handler_invocations, 0)
                self.assertEqual(shop.orders["ORD-101"]["returned"], 0)
                self.assertEqual(len(wrapped.records), 1)
                self.assertFalse(wrapped.records[0].admitted)


if __name__ == "__main__":
    unittest.main()
