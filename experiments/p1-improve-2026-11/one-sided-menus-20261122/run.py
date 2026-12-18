import json, os, pathlib, subprocess, time

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT = ROOT / 'runs/p1-menus-1122'
EXE = ROOT / 'target/release' / ('solvers.exe' if os.name == 'nt' else 'solvers')
CASES = {'dry': 'Ks 7h 2d 3c 9s', 'paired': 'Ks 7h 2d 7c 9s', 'flush': 'Ks 7s 2s 3c 9s', 'turn': 'Ks 7h 2d 3c'}

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if any(OUT.iterdir()):
        raise SystemExit(f'Need a new or empty output directory: {OUT}')
    for case, board in CASES.items():
        for seat in ('full', 'oop', 'ip'):
            street = 'turn, river' if case == 'turn' else 'river'
            line = 'BTN r2.5, BB c / BB x, BTN x' + ('' if case == 'turn' else ' / BB x, BTN x')
            condition = {'full': '', 'oop': '\n  when !in_position { replace bet [33%, a] }', 'ip': '\n  when in_position { replace bet [33%, a] }'}[seat]
            text = f'''schema = "solvers.nlh/v1"
[table]
players = 6
stack = 30
[economics]
kind = "cash"
[economics.rake]
rate = 0
cap = 0
[spot]
line = "{line}"
board = "{board}"
[ranges]
BTN = "AA,KK,QQ,AKs,AQs,KQs,76s"
BB = "JJ,TT,99,AJs,KJs,QJs,T9s,98s"
[tree]
script = \'\'\'
{street} {{
  replace bet [33%, 75%, a]
  replace raise [a]{condition}
}}
\'\'\'
[solver.stop]
target = "0.1%pot"
max_iterations = 1000
'''
            name = f'{case}-{seat}'
            config = OUT / (name + '.toml')
            # The original Windows inputs were hashed with CRLF.
            config.write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
            for cmd in ([str(EXE), 'validate', str(config), '--resources', '--format', 'json'], [str(EXE), 'tree', str(config), '--node', 'all', '--format', 'json'], [str(EXE), 'solve', str(config), '--out', str(OUT / name), '--threads', '1']):
                suffix = cmd[1]
                start = time.perf_counter()
                p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
                elapsed = time.perf_counter() - start
                (OUT / (name + '-' + suffix + '.stdout')).write_text(p.stdout, encoding='utf-8')
                (OUT / (name + '-' + suffix + '.stderr')).write_text(p.stderr, encoding='utf-8')
                (OUT / (name + '-' + suffix + '.meta.json')).write_text(json.dumps({'command': cmd, 'seconds': elapsed, 'exit': p.returncode}, indent=2), encoding='utf-8')
                print(name, suffix, p.returncode, round(elapsed, 3), flush=True)
                if p.returncode:
                    raise SystemExit(p.stderr)
if __name__ == '__main__':
    main()
