"""Decide which solving test suites a pull request must run in CI.

Reads changed paths, one per line, on stdin and prints `suite=true|false`
lines for `$GITHUB_OUTPUT`. A suite is skipped only when every changed path is
listed as unable to affect it, so a new or unknown path runs all suites.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable

# Paths that end in "/" are directories; the others are exact files.
NEVER_SOLVES = (
    "web/",
    "packaging/",
    "tools/",
    "experiments/",
    "docs/",
    "crates/daemon/",
    "crates/protocol/",
    "AGENTS.md",
    "CHANGELOG.md",
    "CLAUDE.md",
    "LICENSE-POLICY.md",
    "README.jp.md",
    "README.md",
)

UNAFFECTED = {
    "postflop": (*NEVER_SOLVES, "crates/cli/", "crates/mw-preflop/"),
    "preflop": (
        *NEVER_SOLVES,
        "crates/cli/",
        "crates/cfr-ref/",
        "crates/hu-engine/",
        "crates/hu-postflop/",
    ),
    "cli": NEVER_SOLVES,
}

# Files under an unaffected directory that the suite's tests read.
READ_BY_TESTS = {
    "postflop": ("crates/cli/tests/fixtures/", "docs/nlh-input-v1.jp.md"),
    "preflop": (),
    "cli": ("docs/cli-reference.jp.md", "docs/nlh-input-v1.jp.md"),
}


def covers(entries: Iterable[str], path: str) -> bool:
    return any(
        path.startswith(entry) if entry.endswith("/") else path == entry
        for entry in entries
    )


def scope(paths: Iterable[str]) -> dict[str, bool]:
    paths = list(paths)
    return {
        suite: any(
            covers(READ_BY_TESTS[suite], path) or not covers(unaffected, path)
            for path in paths
        )
        for suite, unaffected in UNAFFECTED.items()
    }


if __name__ == "__main__":
    for suite, run in scope(sys.stdin.read().splitlines()).items():
        print(f"{suite}={str(run).lower()}")
