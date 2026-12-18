import importlib.util
import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path


MODULE = Path(__file__).parents[1] / "doc_terms.py"
SPEC = importlib.util.spec_from_file_location("doc_terms", MODULE)
terms = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules["doc_terms"] = terms
SPEC.loader.exec_module(terms)
TEST_TEMP_ROOT = Path(__file__).parents[2] / ".cache/tool-tests"


class DocTermsTests(unittest.TestCase):
    def setUp(self):
        TEST_TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.root = TEST_TEMP_ROOT / f"doc-terms-{uuid.uuid4().hex}"
        (self.root / ".git").mkdir(parents=True)
        self.addCleanup(self.cleanup_fixture)
        self.base = self.root / "campaign"
        self.registry = {
            "schema": "doc-terms/v1",
            "include": ["**/*.md"],
            "exclude": ["results/**"],
            "glossary": "glossary.md",
            "terms": [
                {"name": "Simple tree", "group": "tree", "meaning": "the small one", "former": ["S tree"]},
                {"name": "Simple tree plus", "group": "tree", "meaning": "a larger one", "former": []},
            ],
            "abbreviations": [{"name": "SB", "meaning": "small blind"}],
            "ignore_tokens": "[0-9][A-Za-z0-9]*|[AKQJT2-9]{2}[so]?",
            "retired": [{"label": "SB-n", "token": "SB-n", "meaning": "fixed groups"}],
        }
        self.write("campaign/terms.json", json.dumps(self.registry))
        self.write("campaign/glossary.md", "# Glossary\n")

    def cleanup_fixture(self):
        self.assertTrue(self.root.resolve().is_relative_to(TEST_TEMP_ROOT.resolve()))
        shutil.rmtree(self.root)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def load(self):
        return terms.load(self.base / "terms.json")

    def test_rename_rewrites_prose_and_follows_moved_anchors(self):
        self.write("campaign/report.md", "\n".join([
            "# Results on the Simple tree",
            "",
            "The Simple tree beats the Simple tree plus and Simple trees.",
            "| Simple tree | `Simple tree` | [Simple tree](other.md#simple-tree-notes) |",
            "See [above](#results-on-the-simple-tree).",
            "```",
            "Simple tree",
            "[link example](other.md#simple-tree-notes)",
            "```",
        ]))
        self.write("campaign/other.md", "## Simple tree notes\n\n[back](report.md#results-on-the-simple-tree)\n")
        self.write("campaign/results/table.md", "Simple tree\n")
        self.write("docs/index.md", "[in](../campaign/report.md#results-on-the-simple-tree)\n")

        report = terms.rename(self.load(), "Simple tree", "Easy tree")

        self.assertEqual(self.read("campaign/report.md").split("\n"), [
            "# Results on the Easy tree",
            "",
            "The Easy tree beats the Simple tree plus and Simple trees.",
            "| Easy tree | `Simple tree` | [Easy tree](other.md#easy-tree-notes) |",
            "See [above](#results-on-the-easy-tree).",
            "```",
            "Simple tree",
            "[link example](other.md#simple-tree-notes)",
            "```",
        ])
        self.assertEqual(self.read("campaign/other.md"), "## Easy tree notes\n\n[back](report.md#results-on-the-easy-tree)\n")
        self.assertEqual(self.read("campaign/results/table.md"), "Simple tree\n")
        self.assertEqual(self.read("docs/index.md"), "[in](../campaign/report.md#results-on-the-easy-tree)\n")
        self.assertIn("docs/index.md: 1 links", report)
        for name in ("campaign/report.md", "campaign/glossary.md", "campaign/terms.json"):
            self.assertNotIn(b"\r", (self.root / name).read_bytes(), name)
        saved = json.loads(self.read("campaign/terms.json"))
        self.assertEqual(saved["terms"][0]["name"], "Easy tree")
        self.assertEqual(saved["terms"][0]["former"], ["S tree", "Simple tree"])
        self.assertIn("| Easy tree | the small one | S tree、Simple tree |", self.read("campaign/glossary.md"))
        self.assertEqual(terms.check(self.load()), [])

    def test_dry_run_changes_nothing(self):
        self.write("campaign/report.md", "Simple tree\n")
        before = self.read("campaign/terms.json")
        terms.rename(self.load(), "Simple tree", "Easy tree", dry_run=True)
        self.assertEqual(self.read("campaign/report.md"), "Simple tree\n")
        self.assertEqual(self.read("campaign/terms.json"), before)

    def test_rename_refuses_names_in_use_and_points_from_former_names(self):
        with self.assertRaisesRegex(SystemExit, "already used by 'Simple tree plus'"):
            terms.rename(self.load(), "Simple tree", "Simple tree plus")
        with self.assertRaisesRegex(SystemExit, "replaced by 'Simple tree'"):
            terms.rename(self.load(), "S tree", "Easy tree")
        with self.assertRaisesRegex(SystemExit, "abbreviation"):
            terms.rename(self.load(), "Simple tree", "SB")

    def test_check_reports_old_names_codes_abbreviations_links_and_glossary(self):
        self.write("campaign/report.md", "\n".join([
            "The S tree used SB-n with SB and K1 on AKs, 95M and TcTd? no.",
            "`K1` and [K1 link](missing.md) are code or destinations.",
            "[gone](#nowhere)",
        ]))
        findings = terms.check(self.load())
        self.assertEqual(findings, [
            "report.md:1: replaced name 'S tree' (now 'Simple tree')",
            "report.md:1: retired 'SB-n' (SB-n)",
            "report.md:1: abbreviation 'K1' is not in the registry",
            "report.md:1: abbreviation 'TcTd' is not in the registry",
            "report.md:2: abbreviation 'K1' is not in the registry",
            "report.md:3: broken heading link #nowhere",
            "glossary.md: glossary block is out of date (run `glossary`)",
        ])

    def test_check_passes_after_glossary_regeneration(self):
        self.write("campaign/report.md", "# Plan\n\nThe Simple tree plus and SB on AKs.\n")
        registry = self.load()
        path = registry.glossary
        path.write_text(terms.with_glossary(registry, path.read_text(encoding="utf-8")), encoding="utf-8")
        self.assertEqual(terms.check(self.load()), [])
        self.assertEqual(terms.with_glossary(registry, self.read("campaign/glossary.md")), self.read("campaign/glossary.md"))

    def test_github_anchor_rules(self):
        self.assertEqual(terms.slug("cashの参照の木での比べ（U19）"), "cashの参照の木での比べu19")
        self.assertEqual(terms.slug("Use `fold_cards` and [links](x.md) now!"), "use-fold_cards-and-links-now")
        self.assertEqual(terms.anchors("# A\n## A\n```\n# A\n```\n# A"), ["a", "a-1", "a-2"])


if __name__ == "__main__":
    unittest.main()
