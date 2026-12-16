"""Serialize Orca's P1 experiment coordinators. No cloud calls or automatic stale-lock expiry."""
import argparse
import os
from pathlib import Path
import sys

DEFAULT = Path(__file__).resolve().parents[2] / 'runs' / 'p1-continuation'


def gate(action, directory, owner):
    ready, active, stop = (directory / name for name in ('ready', 'active', 'stop'))
    if action == 'precheck':
        return ready.is_file() and not active.exists() and not stop.exists()
    directory.mkdir(exist_ok=True, parents=True)
    if action == 'stop':
        # A durable stop wins even if an owner is in the middle of yielding.
        stop.touch()
        return True
    if action == 'grant':
        # Initial explicit user authorization only. Never undo an existing stop.
        if stop.exists() or active.exists():
            return False
        with ready.open('x'):
            return True
    if not owner:
        raise ValueError('claim and release require an identifiable Orca coordinator')
    if action == 'claim':
        if not gate('precheck', directory, None):
            return False
        with active.open('x', encoding='utf-8') as f:
            f.write(owner)
        # If the host fails between these operations, active still blocks every new run.
        ready.unlink()
        if stop.exists():
            active.unlink()
            return False
        return True
    if not active.exists() or active.read_text(encoding='utf-8') != owner:
        return False
    if not stop.exists():
        with ready.open('x'):
            pass
    active.unlink()
    return True


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('grant', 'precheck', 'claim', 'release', 'stop'))
    p.add_argument('--directory', type=Path, default=DEFAULT)
    p.add_argument('--owner', default=os.environ.get('ORCA_TERMINAL_HANDLE') or os.environ.get('ORCA_SESSION_ID'))
    a = p.parse_args()
    try:
        ok = gate(a.action, a.directory, a.owner)
    except (FileExistsError, FileNotFoundError):
        ok = False
    sys.exit(0 if ok else 1)
