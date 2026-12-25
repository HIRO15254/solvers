import json
import unittest

from compare import CLASSES
from id_pairs import summarize


def judgment(path, actor, actions, hands):
    probabilities = [None] * len(CLASSES)
    ev = [None] * len(CLASSES)
    reach = [0.0] * len(CLASSES)
    for hand, reached, frequencies, values in hands:
        i = CLASSES.index(hand)
        probabilities[i], ev[i], reach[i] = frequencies, values, reached
    return dict(path=path, actor=actor, actions=actions, probabilities=probabilities, ev=ev, reach=reach)


class PairMetricsTests(unittest.TestCase):
    def test_rfi_unweighted_by_reach_and_counts_overlap(self):
        root = judgment([], 0, ["fold", "raise-to:3"], [
            ("AA", 0.01, [0.9, 0.1], [0, 0.004]),
            ("AKs", 0.5, [0.1, 0.9], [0, -0.020]),
            ("AQs", 0, [0.5, 0.5], [0, 999]),
        ])
        result = summarize(iter([root]), 3)
        rfi = result["rfi"]
        self.assertAlmostEqual(rfi["weight"], 0.9)
        self.assertAlmostEqual(rfi["signed"], (6 * 0.004 - 4 * 0.020) / 10)
        self.assertAlmostEqual(rfi["absolute"], (6 * 0.004 + 4 * 0.020) / 10)
        self.assertEqual((rfi["mixed"], rfi["positive"], rfi["noise"]), (2, 1, 1))
        self.assertEqual(result["by_seat"]["BTN"]["rfi"]["mixed"], 2)
        self.assertIsNone(result["by_seat"]["BB"]["rfi"]["signed"])

    def test_distinct_raise_sizes_and_call_stages(self):
        open_ = judgment(["raise-to:3"], 1,
                         ["raise-to:9", "call:2", "fold", "raise-to:150:all-in"], [
            ("AA", 1.01, [0.2, 0.3, 0.4, 0.1], [4, 2, 1, -5]),
        ])
        threebet = judgment(["raise-to:3", "raise-to:9"], 0,
                            ["fold", "raise-to:20", "call:6"], [
            ("AA", 0.25, [0.5, 0.25, 0.25], [0, -3, -2]),
        ])
        another_open = judgment(["fold", "raise-to:4"], 2, ["fold", "call:2"], [
            ("AA", 0.25, [0.5, 0.5], [1, 3]),
        ])
        irrelevant = judgment(["raise-to:3", "raise-to:9", "raise-to:20"], 1,
                              ["fold", "raise-to:150:all-in", "call:11"], [
            ("AA", 0.5, [0.2, 0.3, 0.5], [1, 25, 25]),
        ])
        result = summarize([open_, threebet, another_open, irrelevant], 3)
        three_fold = result["3bet_vs_fold"]
        self.assertAlmostEqual(three_fold["weight"], 6 * 1.01 * 0.4 * (0.2 + 0.1))
        self.assertAlmostEqual(three_fold["signed"], 0)
        self.assertAlmostEqual(three_fold["absolute"], 4)
        self.assertEqual({tuple(r["actions"]): r["signed"] for r in three_fold["by_size"]}, {
            ("raise-to:9", "fold"): 3, ("raise-to:150:all-in", "fold"): -6,
        })
        self.assertAlmostEqual(result["3bet_vs_call"]["signed"], -1)
        self.assertEqual({tuple(r["prior_raises"]): r["signed"]
                          for r in result["call_vs_fold_vs_open"]["by_size"]}, {
            ("raise-to:3",): 1, ("raise-to:4",): 2,
        })
        self.assertEqual(result["call_vs_fold_vs_3bet"]["signed"], -2)
        self.assertEqual(result["4bet_vs_fold"]["signed"], -3)
        self.assertEqual(result["4bet_vs_call"]["signed"], -1)

    def test_unopened_blinds_exclude_limped_pot(self):
        result = summarize([
            judgment(["fold"], 1, ["check", "raise-to:3"], [("AA", 0.5, [0.5, 0.5], [0, 2])]),
            judgment(["fold", "check"], 2, ["raise-to:3", "check"],
                     [("AA", 0.25, [0.5, 0.5], [0, 2])]),
            judgment(["call:1", "check"], 2, ["raise-to:3", "check"],
                     [("AA", 1, [0.5, 0.5], [999, 0])]),
        ], 3)
        self.assertEqual(result["sb_raise_vs_check"]["signed"], 2)
        self.assertEqual(result["bb_raise_vs_check"]["signed"], -2)
        self.assertEqual(result["bb_raise_vs_check"]["weight"], 6 * 0.25 * 0.25)
        self.assertEqual(result["rfi"]["weight"], 0)

    def test_pure_reversals_and_missing_values_at_zero_mixed_mass(self):
        response = judgment(["raise-to:3"], 2, ["raise-to:9", "call:2", "fold"], [
            ("AA", 0.5, [1, 0, 0], [-0.125, None, 0]),
            ("AKs", 0.25, [0, 0, 1], [0.25, None, 0]),
            ("AQs", 0.5, [1, 0, 0], [-0.004, None, 0]),
            ("AJs", 0.5, [0, 1, 0], [-20, 0, 0]),
            ("ATs", 0.5, [0.5, 0, 0.5], None),
            ("A9s", 0.5, [0.5, 0, 0.5], [None, 0, 0]),
            ("A8s", None, [0.5, 0, 0.5], [20, 0, 0]),
        ])
        report = summarize([None, response], 3)
        pair = report["3bet_vs_fold"]
        self.assertEqual(report["missing_judgments"], 1)
        self.assertEqual((pair["missing"], pair["off_path"]), (3, 162))
        self.assertEqual((pair["pure"], pair["pure_reversals"]), (3, 2))
        self.assertEqual(pair["pure_reversal_weight"], 4)
        self.assertEqual(pair["pure_gap"], (3 * 0.125 + 1 * 0.25) / 4)
        self.assertEqual(pair["pure_max_gap"], 0.25)
        self.assertEqual(pair["weight"], 0)
        self.assertIsNone(pair["signed"])
        self.assertIsNone(pair["absolute"])
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False))["3bet_vs_fold"]["missing"], 3)


if __name__ == "__main__":
    unittest.main()
