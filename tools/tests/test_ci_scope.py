import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import ci_scope  # noqa: E402

SUITE_CRATES = {
    "postflop": ("cfr-ref", "hu-engine", "hu-postflop"),
    "preflop": ("mw-preflop",),
    "cli": ("cli",),
}


def suites(*paths):
    return {suite for suite, run in ci_scope.scope(paths).items() if run}


def workspace_dependencies(crate):
    manifest = (ROOT / "crates" / crate / "Cargo.toml").read_text(encoding="utf-8")
    names = re.findall(r"^([a-z0-9-]+)(?:\.workspace)?\s*=", manifest, re.MULTILINE)
    return {name for name in names if (ROOT / "crates" / name / "Cargo.toml").is_file()}


class ScopeTest(unittest.TestCase):
    def test_gui_and_document_changes_run_no_solving_suite(self):
        self.assertEqual(
            suites("web/src/App.tsx", "docs/app-architecture.md", "crates/daemon/src/api.rs"),
            set(),
        )

    def test_each_product_runs_its_own_suite_and_the_cli(self):
        self.assertEqual(suites("crates/mw-preflop/src/trunk_run.rs"), {"preflop", "cli"})
        self.assertEqual(suites("crates/hu-engine/src/lib.rs"), {"postflop", "cli"})
        self.assertEqual(suites("crates/cli/src/lib.rs"), {"cli"})

    def test_one_affecting_path_is_enough(self):
        self.assertEqual(suites("web/src/App.tsx", "crates/cli/src/lib.rs"), {"cli"})

    def test_unknown_and_shared_paths_run_everything(self):
        for path in ("Cargo.lock", ".github/workflows/ci.yml", "crates/spot/src/lib.rs", "new/x"):
            self.assertEqual(suites(path), {"postflop", "preflop", "cli"}, path)

    def test_documents_read_by_tests_count(self):
        self.assertEqual(suites("docs/nlh-input-v1.jp.md"), {"postflop", "cli"})
        self.assertEqual(suites("docs/cli-reference.jp.md"), {"cli"})
        self.assertEqual(suites("crates/cli/tests/fixtures/a.toml"), {"postflop", "cli"})

    def test_a_changed_dependency_runs_every_suite_that_builds_it(self):
        for suite, crates in SUITE_CRATES.items():
            seen, queue = set(), list(crates)
            while queue:
                crate = queue.pop()
                if crate not in seen:
                    seen.add(crate)
                    queue.extend(workspace_dependencies(crate))
            for crate in seen:
                self.assertIn(suite, suites(f"crates/{crate}/src/lib.rs"), crate)

    def test_listed_paths_exist(self):
        entries = {*ci_scope.NEVER_SOLVES}
        for group in (*ci_scope.UNAFFECTED.values(), *ci_scope.READ_BY_TESTS.values()):
            entries.update(group)
        for entry in entries:
            self.assertTrue((ROOT / entry).exists(), entry)


if __name__ == "__main__":
    unittest.main()
