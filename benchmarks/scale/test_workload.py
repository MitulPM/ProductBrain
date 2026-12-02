"""Focused development checks, runnable with unittest discover -s benchmarks/scale."""

import unittest

from benchmarks.scale.run import TIERS
from benchmarks.scale.workload import generate


class WorkloadTests(unittest.TestCase):
    def test_deterministic_reference_and_revision_history(self):
        config = TIERS["reference"]
        records, manifest = generate(config)
        self.assertEqual((records, manifest), generate(config))
        self.assertNotEqual(manifest["input_sha256"], generate(config | {"seed": 13})[1]["input_sha256"])
        self.assertEqual(len({node for row in records for node in row["entities"]}), 100)
        self.assertEqual(sum(len(row["edges"]) for row in records), 500)
        self.assertGreater(manifest["source_versions"], manifest["logical_sources"])
        self.assertGreater(manifest["isolates"], 0)
        self.assertGreaterEqual(len(manifest["predicates"]), 4)

    def test_invalid_config_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid scale"):
            generate(TIERS["reference"] | {"edges_per_source": 13})
