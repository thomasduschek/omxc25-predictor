from decimal import Decimal
import unittest

from src.free_float_review import compare


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.rows = [(f"A{i:02}", 1000 - 10 * i, 1000 - 10 * i, i, 1.0)
                     for i in range(1, 36)]
        self.rows += [("B36", 700, 600, 36, 0.857)]

    def test_swap_and_keep_input_unchanged(self):
        changes = {"A35": {"factor": Decimal(".75"), "quality": "scenario"},
                   "B36": {"factor": Decimal(".95"), "quality": "scenario"}}
        result = compare(self.rows, changes)
        self.assertEqual(result["added_to_top35"], ["B36"])
        self.assertEqual(result["removed_from_top35"], ["A35"])
        self.assertEqual(self.rows[-1][-1], .857)

    def test_unknown_ticker_is_not_ignored(self):
        with self.assertRaises(ValueError):
            compare(self.rows, {"UNKNOWN": {"factor": Decimal(".42"), "quality": "test"}})

    def test_duplicate_rows_are_rejected(self):
        with self.assertRaises(ValueError):
            compare(self.rows + [self.rows[0]], {})

    def test_equal_values_use_ticker_tie_break(self):
        o = {"B36": {"factor": Decimal(650) / Decimal(700), "quality": "scenario"}}
        self.assertEqual(compare(self.rows, o)["added_to_top35"], [])
