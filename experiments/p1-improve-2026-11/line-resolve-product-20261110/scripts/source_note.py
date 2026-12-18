"""Replaces the source note of a manifest written by tools/manifest.py.

    python source_note.py MANIFEST_JSON

The campaign tool writes a note for probe measurements. This record measures
the product CLI built from sourceCommit, which contains the product change.
"""

import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
manifest = json.loads(path.read_text(encoding="utf-8"))
manifest["sourceNote"] = (
    "the product CLI (solvers) built from sourceCommit, which adds profile.freeze_upstream.line; "
    "no probe and no patch is used"
)
# The tool also lists a probe binary left by earlier measurements; none is used here.
manifest["binariesNotInGit"] = {
    name: digest for name, digest in manifest["binariesNotInGit"].items() if not name.startswith("p1_probe")
}
path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
