import unittest

from research.adapters.crm_adapter import select_dev


class CrmAdapterTests(unittest.TestCase):
    def test_dev_manifest_is_pinned_and_heldout_is_disjoint(self):
        selected, manifest = select_dev("customer_support", 10)
        selected_ids = [task["id"] for task in selected]
        self.assertEqual(selected_ids, manifest["task_ids"])
        self.assertEqual(len(set(selected_ids)), 10)
        self.assertEqual(manifest["split"], "first_20_canonical_tasks_dev_pilot_prefix")
        self.assertEqual(len(manifest["dev_ids"]), 20)
        self.assertTrue(set(selected_ids).issubset(manifest["dev_ids"]))
        self.assertEqual(manifest["held_out_count"], 535)
        self.assertEqual(manifest["domain_held_out_count"], 105)
        self.assertEqual(manifest["total_benchmark_count"], 555)
        self.assertEqual(manifest["benchmark_commit"], "08d474628c2e4bd287b84bd7fb49f8d8e4ec316f")


if __name__ == "__main__":
    unittest.main()
