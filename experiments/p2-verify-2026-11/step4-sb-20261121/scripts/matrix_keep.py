#!/usr/bin/env python3
"""matrix_run.py with three small source patches, applied at start-up (matrix_run.py itself is not edited).

The recorded runner deletes a line's Postflop stores once every variant of the line is done, cannot restrict a
variant to some lines, and trains every variant it does not find complete. Step 4 (B1/B2) needs the S0 reference
stores kept, variants that apply to a subset of the lines, and reference stores supplied from outside. The patches:

  1. complete(): a variant with a "lines" list (BAND:INDEX strings) counts as complete on the other lines; a
     variant with "existing": true counts as complete on a line whose postflop.bin is already in place.
  2. a variant with "keep": true is not deleted by the final clean-up, and the moment such a step is done its
     store is hard-linked into --keep-dir/BAND/own-VARIANT/trainI/postflop.bin (a job cut short still has the
     stores of the finished steps).
  3. the new option --keep-dir.

Every patch is an exact text replacement that must match once; if matrix_run.py changes, this script stops.
Usage: python3 matrix_keep.py <the arguments of matrix_run.py> [--keep-dir DIR]
matrix_run.py is looked up next to this file, then at the path in MATRIX_RUN, then in the worktree layout.
"""
import os
import sys
from pathlib import Path

PATCHES = [
    # 1. variants that apply to some lines only, and reference stores supplied from outside
    ("    def complete(name, row):\n        d, diag = paths(name, row)\n",
     "    def complete(name, row):\n"
     "        v = variants[name]\n"
     "        if v.get('lines') is not None and f'{row[0]}:{row[1]}' not in v['lines']:\n"
     "            return True  # patch: this variant does not apply to this line\n"
     "        d, diag = paths(name, row)\n"
     "        if v.get('existing') and (d / 'postflop.bin').is_file():\n"
     "            return True  # patch: a reference store supplied with the inputs\n"),
    # 2a. the moment a "keep" step is done, hard-link its store into --keep-dir
    ("            stamp('STEP_DONE ' + tag, results)\n",
     "            stamp('STEP_DONE ' + tag, results)\n"
     "            if v.get('keep') and args.keep_dir:  # patch\n"
     "                import shutil\n"
     "                dest = args.keep_dir / band / ('own-' + name) / d.name / 'postflop.bin'\n"
     "                dest.parent.mkdir(parents=True, exist_ok=True)\n"
     "                dest.unlink(missing_ok=True)\n"
     "                try:\n"
     "                    os.link(d / 'postflop.bin', dest)\n"
     "                except OSError:\n"
     "                    shutil.copy2(d / 'postflop.bin', dest)\n"),
    # 2b. the final clean-up does not delete the stores of variants marked "keep"
    ("                (paths(name, row)[0] / 'postflop.bin').unlink(missing_ok=True)\n",
     "                if not variants[name].get('keep'):  # patch\n"
     "                    (paths(name, row)[0] / 'postflop.bin').unlink(missing_ok=True)\n"),
    # 3. the option
    ("    p.add_argument('--flops-override', type=Path)\n",
     "    p.add_argument('--flops-override', type=Path)\n"
     "    p.add_argument('--keep-dir', type=Path, help='link the stores of variants marked keep (trained here) into DIR')\n"),
]


def locate():
    here = Path(__file__).resolve().parent
    candidates = []
    if os.environ.get('MATRIX_RUN'):
        candidates.append(Path(os.environ['MATRIX_RUN']))
    candidates.append(here / 'matrix_run.py')
    if len(here.parents) > 2:  # the worktree layout; on the instance this file sits in the home folder
        candidates.append(here.parents[2] / 'p2-abstraction-2026-11' / 'bench' / 'aws' / 'matrix_run.py')
    for c in candidates:
        if c.is_file():
            return c
    raise SystemExit('matrix_run.py not found (set MATRIX_RUN)')


def patched_source(path=None):
    path = path or locate()
    src = path.read_text(encoding='utf-8')
    for old, new in PATCHES:
        if src.count(old) != 1:
            raise SystemExit(f'matrix_keep: patch anchor found {src.count(old)} times in {path}:\n{old}')
        src = src.replace(old, new)
    return src, path


def load_namespace():
    """The patched module as a dict (its main() is not run); used by matrix_dryrun.py."""
    src, path = patched_source()
    ns = {'__name__': 'matrix_run_keep', '__file__': str(path)}
    exec(compile(src, str(path) + ' (patched)', 'exec'), ns)
    return ns


def main():
    src, path = patched_source()
    sys.argv[0] = str(path)
    exec(compile(src, str(path) + ' (patched)', 'exec'), {'__name__': '__main__', '__file__': str(path)})


if __name__ == '__main__':
    main()
