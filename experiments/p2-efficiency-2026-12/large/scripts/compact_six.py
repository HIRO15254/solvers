"""Build and inspect the six-seat Large without running a solve."""
import os
import subprocess
import tomllib
from pathlib import Path

from id_persistence import checksum, load, write
from seat_capacity import BINARIES, DROPPED, GIB, RECORDS, STUDY, replace_once, validate

WORK = STUDY / 'study217'
SOURCE = RECORDS / 'large-approved.toml'
OUTPUT = RECORDS / 'large-6max.toml'
DUMP = Path('target/release/examples/preflop_tree_dump' + ('.exe' if os.name=='nt' else ''))


def six_seats():
    text = SOURCE.read_text(encoding='utf8')
    original = tomllib.loads(text)
    for old, new in [('8-max 150bb', '6-max 150bb'), ('players = 8', 'players = 6'),
                     ('[LJ, HJ, CO, BTN]', '[HJ, CO, BTN]')]:
        text = replace_once(text, old, new)
    # Six-handed UTG has five seats behind, i.e. it plays the role of eight-handed LJ.
    for name in DROPPED[6]:
        text = replace_once(text, f'{name} = "random"\n', '')
    settings = tomllib.loads(text)
    assert settings['tree']['params']['ip_flat_limit'] == 1
    assert settings['solver'] == original['solver'] and settings['economics'] == original['economics']
    return text


def dump(path):
    target = WORK / (path.stem + '-tree.json')
    subprocess.run([DUMP, '--config', path, '--output', target], check=True, timeout=20)
    return {tuple(row['path']): (row['actor'],row['actions']) for row in load(target)['nodes']}


def check_menus(six, eight):
    expected = {p[2:]: (seat if seat < 3 else seat - 2, actions)
                for p, (seat,actions) in eight.items() if p[:2] == ('fold','fold')}
    assert six == expected, 'menu or actor differs from the eight-seat double-fold subtree'
    f, c, r = 'fold', 'call:3', 'raise-to:3'
    assert six[()] == (3,[f,r]) and six[(r,)] == (4,[f,c,'raise-to:12'])
    assert six[(r,c)] == (5,[f,'raise-to:15'])
    assert six[(r,c,f)] == (0,[f,'raise-to:15'])
    assert six[(r,c,f,f)] == (1,[f,'call:2','raise-to:17'])
    assert six[(r,c,f,f,f)] == (2,[f,'call:2','raise-to:17'])
    assert six[(r,c,f,f,'call:2')] == (2,[f,'raise-to:16'])
    assert six[(f,)*4] == (1,['check',r]) and six[(f,)*4+('check',)] == (2,['check',r])
    assert six[(r,'raise-to:12',f,'raise-to:27',f,f)] == (3,[f,'call:24','raise-to:54','raise-to:150:all-in'])
    count = sum('raise-to:54' in a or 'raise-to:66' in a for _,a in six.values())
    return dict(decisions=len(six), nodes=1+sum(len(a) for _,a in six.values()), small5bet=count)


def run():
    WORK.mkdir(exist_ok=True)
    cli = next(p for p in BINARIES if p.exists())
    raw = six_seats()
    rows = {}
    for t in [8,12,16,20,24,28,32]:
        path = WORK / f'six-{t}.toml'
        path.write_bytes(replace_once(raw,'threads = 24',f'threads = {t}').encode('utf8'))
        code, out, err, _ = validate(cli, WORK, path)
        if code:
            raise RuntimeError((err.read_text(encoding='utf8'),out.read_text(encoding='utf8')[:600]))
        result = load(out)
        assert result['start']['pot']==3 and result['table']['firstActor']=='UTG'
        resources = result['resources']
        rows[t] = dict(nodes=resources['nodes'], bytes=resources['memoryEstimateBytes'])
        print(t, rows[t]['nodes'], round(rows[t]['bytes']/GIB,3),flush=True)
    pick = next((t for t in [16,12,8] if rows[t]['bytes'] <= 0.8*32*GIB),24)
    path = WORK / f'six-{pick}.toml'
    checks = check_menus(dump(path),dump(SOURCE))
    assert all(r['nodes']==checks['nodes'] for r in rows.values())
    print(checks, 'threads', pick)
    data = path.read_bytes()
    OUTPUT.write_bytes(data)
    (STUDY/'public'/OUTPUT.name).write_bytes(data)
    write(RECORDS/'compact-six.json',dict(source=checksum(SOURCE), config=checksum(OUTPUT),
                                         threads=pick, menus=checks, resources=rows))


if __name__ == '__main__':
    run()
