"""Writes EXPERIMENT/manifest.json for an experiment of p1-improve-2026-11.

    python manifest.py EXPERIMENT_DIR --source COMMIT --reproduction TEXT \
        [--config PATH]... [--command TEXT]... [--note TEXT] [--patch PATH]...

Run from the repository root. Hashes are SHA-256 of the file bytes with CRLF
normalised to LF, so they do not depend on the checkout's line-ending setting.
The probe binary is hashed as built (target/release/p1_probe[.exe]); it is not
kept in Git. Standard library only.
"""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

CAMPAIGN = Path("experiments/p1-improve-2026-11")


def sha(path, text=True):
    data = Path(path).read_bytes()
    if text:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def out(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("experiment")
    ap.add_argument("--source", required=True)
    ap.add_argument("--reproduction", required=True)
    ap.add_argument("--config", action="append", default=[])
    ap.add_argument("--command", action="append", default=[])
    ap.add_argument("--patch", action="append", default=[])
    ap.add_argument("--binary", action="append", default=[])
    ap.add_argument("--note")
    args = ap.parse_args()

    exp = Path(args.experiment)
    binaries = {}
    for exe in [*args.binary, "target/release/p1_probe.exe", "target/release/p1_probe"]:
        if Path(exe).is_file():
            binaries[Path(exe).name] = sha(exe, text=False)
    results = {
        p.relative_to(exp).as_posix(): sha(p)
        for p in sorted((exp / "results").rglob("*"))
        if p.is_file()
    }
    manifest = {
        "reproduction": args.reproduction,
        "sourceCommit": out("git", "rev-parse", args.source),
        "sourceNote": "product code unchanged unless a patch is listed; the probe is built from tools/p1_probe.rs "
        "by tools/build_probe.sh, which copies it into crates/hu-postflop/examples/ only for the build",
        "toolchain": f"{out('rustc', '--version')}; {out('cargo', '--version')}; "
        "RUSTFLAGS from .cargo/config.toml (-C target-cpu=native)",
        "machine": "local Windows 11 PC, Intel Core i7-10700KF (8 cores / 16 threads), 32 GB RAM; "
        "timings are local-only and not acceptance evidence",
        "tools": {
            p.relative_to(CAMPAIGN).as_posix(): sha(p)
            for p in sorted((CAMPAIGN / "tools").iterdir())
            if p.is_file()
        },
        "patches": {Path(p).as_posix(): sha(p) for p in args.patch},
        "binariesNotInGit": binaries,
        "configs": {Path(c).as_posix(): sha(c) for c in args.config},
        "results": results,
        "commands": args.command,
    }
    if args.note:
        manifest["note"] = args.note
    (exp / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{exp / 'manifest.json'}: {len(results)} results, {len(manifest['configs'])} configs")


if __name__ == "__main__":
    main()
