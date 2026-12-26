# Shared tools

This directory contains reusable repository helpers. Python tests live in
`tools/tests/`. The [retained Multiway validation scripts](../experiments/multiway-2026-09/scripts/README.md)
support the historical quality evidence. The other frozen runners and tests are in
`experiments/multiway-2026-09/scripts/` at the tag `archive/pre-1.0-cleanup`.

- `workspace_audit.py`: read-only workspace and Git hygiene report.
- `check_docs.py`: checks the canonical documentation entrypoints, local Markdown
  link destinations, and retired plan/specification paths in current documentation.
- `doc_terms.py`: keeps the names used in a set of Markdown documents in one JSON
  registry (for example `experiments/p2-verify-2026-11/terms.json`). `rename OLD NEW`
  rewrites a name in the prose of every document in scope, follows the heading
  anchors it changes (including links from elsewhere in the repository), and
  regenerates the registry's glossary block; `check` reports replaced names,
  retired codes, abbreviations missing from the registry, broken heading links
  and a stale glossary block. Code spans, fenced code and link destinations are
  never rewritten.
- `plot_convergence.py`: plot solver progress files.
- `../packaging/third-party.sh`: generate release license notices using Cargo
  metadata/tree and the locked crates.io/npm source archives. Requires Cargo
  and Python **3.11+**, not cargo-about, npm installation, or a Rust build.
  From the repository root run `sh packaging/third-party.sh`; it writes
  `packaging/THIRD-PARTY-LICENSES.txt`. Network access is needed initially for
  Cargo sources and the integrity-checked production npm tarballs. Keep Cargo's
  registry archive cache and `.cache/third-party/npm/` for subsequent
  `sh packaging/third-party.sh --offline --check` runs. `--output PATH` selects
  another output; `PYTHON` selects a Python executable (including a path with
  spaces on Windows Git Bash). The four-target union covers the `cli` and
  `daemon` normal/build dependency graph with release default features, including
  proc macros/build tools conservatively but excluding dev-only dependencies.
  Production npm dependencies (including peers/transitives) and all vendored
  font assets are inventoried separately. The generator rejects any SPDX
  branch outside `packaging/third-party.json`'s explicit allowlist, including
  GPL/AGPL/LGPL/MPL and unknown licenses, and never substitutes generic license
  text. OFL-1.1 is allowed for fonts only. Historical non-SPDX/multi-component
  Rust licenses have version, lock checksum, and text-hash-pinned reviews in
  that config (including legacy OpenSSL/SSLeay attribution and bundled zstd's
  BSD alternative, not its GPL alternative). Update those reviews when
  dependencies change. Output has LF endings, stable ordering, lock/config
  fingerprints, and no timestamps or machine-local source paths. Complete
  notices are replaced atomically only after every input passes. Release
  packaging must require this file and check it after dependency/font updates.

Run the lightweight checks with the Python standard library (Python 3.11+):

```sh
python -m unittest discover -s tools/tests -v
python tools/check_docs.py
python tools/workspace_audit.py --json
```

The documentation checker scans root Markdown files and Markdown under `docs/`,
`tools/`, `examples/`, and `crates/`. It skips fenced and inline code links,
remote URLs, and heading anchors. Historical `experiments/` documents are not
scanned, but links into them from current documentation must resolve. Research
surveys under `docs/research/` and decision records under `docs/decisions/` may
mention retired document paths as historical text; their actual links must
still resolve. This is a file-link check, not a complete Markdown parser or a
remote-link/anchor validator. It does not duplicate task state from Linear.

Tool tests use disposable `.cache/tool-tests/` fixtures, never Cargo's `target/`.
The workspace audit reports `experiments/` separately alongside build output,
scratch runs, caches, source, and documentation; it does not delete anything.

CI runs the Python checks alongside the standard Rust verification, and exercises
CLI checkpoint and daemon HTTP behavior on Windows and macOS (resume equivalence
is additionally checked on Windows). Expensive acceptance tests remain in the
manually dispatched acceptance workflow.

See the [legacy Multiway experiment index](../experiments/multiway-2026-09/README.md)
for retained evidence. Its archived benchmark and cloud runners are not current development commands.

The products and their quality goals are defined in
[docs/products.jp.md](../docs/products.jp.md); the migration steps are in the
[restructure plan](../docs/plans/two-product-restructure.jp.md).
