import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import p1_leaf

LINE = "fold/fold/fold/raise-to:2500/fold/call:2500"


def profile():
    nodes = []
    labels = LINE.split("/")
    for index, (actor, label) in enumerate(zip([3, 4, 5, 0, 1, 2], labels)):
        p = 0.5 if actor == 0 else 0.75 if actor == 2 else 1.0
        nodes.append({"path": labels[:index], "actor": actor, "actions": [label, "other"],
                      "probabilities": [[p, 1 - p] for _ in range(169)]})
    return {"nodes": nodes}


def config(tournament=False):
    table = {"players": 6, "bb_chips": 1000, "stack": 100}
    economics = {"kind": "cash", "rake": {"rate": 0.05, "cap": 4}}
    if tournament:
        del table["stack"]
        table["stacks"] = dict(zip(p1_leaf.SEATS[6], [60, 40, 25, 20, 15, 10]))
        table["bb_ante"] = 1
        economics = {"kind": "tournament", "payouts": [40, 25, 15, 10, 6, 4], "outside_field": []}
    return {"table": table, "economics": economics,
            "tree": {"script": "flop, turn, river { replace bet [50%, a] remove raise }"}}


class GeneratorTest(unittest.TestCase):
    def test_cash_and_asymmetric_tournament(self):
        for tournament in (False, True):
            with self.subTest(tournament=tournament):
                source = config(tournament)
                output = tomllib.loads(p1_leaf.generate(source, profile(), LINE))
                self.assertEqual(output["table"], source["table"])
                self.assertEqual(output["economics"], source["economics"])
                self.assertEqual(output["spot"]["line"], "BTN r2500c, BB c")
                self.assertEqual(output["tree"], source["tree"])
                self.assertTrue(output["ranges"]["BTN"].startswith("AA:0.5,"))
                self.assertTrue(output["ranges"]["BB"].startswith("AA:0.75,"))
                self.assertEqual(output["solver"]["stop"]["target"],
                                 "0.01%prizes" if tournament else "0.3%pot")

    def test_repeated_actor_reach_is_multiplied(self):
        p = profile()
        # Two decisions by BTN before the BB call.
        labels = "fold/fold/fold/raise-to:2500/fold/raise-to:7500/call:7500".split("/")
        actors = [3, 4, 5, 0, 1, 2, 0]
        p["nodes"] = [{"path": labels[:i], "actor": actor, "actions": [label],
                       "probabilities": [[0.5] for _ in range(169)]}
                      for i, (actor, label) in enumerate(zip(actors, labels))]
        doc = tomllib.loads(p1_leaf.generate(config(), p, "/".join(labels)))
        self.assertTrue(doc["ranges"]["BTN"].startswith("AA:0.25,"))

    def test_menu_and_overrides(self):
        out = tomllib.loads(p1_leaf.generate(config(), profile(), LINE, "raise", "0.2%pot", "1m"))
        self.assertIn("replace raise [50%, 100%, a]", out["tree"]["script"])
        self.assertEqual(out["solver"]["stop"]["target"], "0.2%pot")
        self.assertEqual(out["run"]["max_time"], "1m")
        with tempfile.TemporaryDirectory() as directory:
            menus = Path(directory) / "menus.py"
            menus.write_text('MENUS = {"custom": ("river { replace bet [42%, a] }", (0, 1, 2))}', encoding="utf-8")
            script = p1_leaf.menu_script("custom", config(), menus)
            self.assertIn("42%", script)
            self.assertIn("flop { remove bet remove raise }", script)

    def test_invalid_leaf_and_weight(self):
        with self.assertRaises(ValueError):
            p1_leaf.generate(config(), profile(), "fold")
        with self.assertRaises(ValueError):
            p1_leaf.generate(config(), profile(), LINE, min_weight=float("nan"))

    def test_cli_validation_when_binary_available(self):
        binary = Path(__file__).resolve().parents[4] / "target" / "debug" / "solvers.exe"
        if not binary.exists():
            self.skipTest("prebuilt solvers.exe not available")
        for tournament in (False, True):
            with self.subTest(tournament=tournament), tempfile.TemporaryDirectory() as directory:
                result = Path(directory) / "p1.toml"
                result.write_text(p1_leaf.generate(config(tournament), profile(), LINE), encoding="utf-8")
                command = subprocess.run([str(binary), "validate", str(result)], capture_output=True, text=True)
                self.assertEqual(command.returncode, 0, command.stdout + command.stderr)


if __name__ == "__main__":
    unittest.main()
