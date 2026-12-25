"""Reprice the same training runs at their common final iteration with fixed continuations."""
import argparse
import json
from pathlib import Path
from statistics import mean

from bank_replay import replay
from handoff_run import ARMS, CLOCKS, SEEDS
from planes_check import cohort, gaps
from screen import checksum


def measure(binary, cache, root, out, name):
    bank = root/name
    original = json.loads((bank/'trial.json').read_bytes())
    n = original['seats']
    if name not in (f'frozen{n}-handoff', f'dense{n}-handoff'):
        raise ValueError('not an independent handoff bank')
    cases = [f'{g}{n}-{arm}' for g in 'ab' for arm in ('ref', 'forget')]
    docs = [json.loads((root/c/'trial.json').read_bytes()) for c in cases]
    for c,r in zip(cases,docs,strict=True):
        base = docs[2*(c[0]=='b')]
        if (r['seed']!=SEEDS[n][c[0]=='b'] or r['seed']==original['seed'] or
                r['arm']!='seed3+shallow'+ARMS[c.split('-')[1]] or r['steps']!=CLOCKS[n][0] or
                any(r[k]!=base[k] for k in ('prefix','config','steps','binary','eval_seed','threads')) or
                r['binary']!=original['binary'] or [c,'clock'] not in original['compare'] or
                checksum(root/c/'pf-all.json')!=checksum(root/c/f"{r['steps']}.json")):
            raise ValueError('unpaired training runs')
    # Reproduce one prior imported clock result alongside the four new policies.
    paths = [root/c/'pf-all.json' for c in cases]+[root/cases[0]/'pf-clock.json']
    dest = out/name
    result = replay(binary, cache, bank, dest, paths)
    scores = result.pop('scores')
    for before,after in zip(original['scores'][2:4],scores[-2:],strict=True):
        seed = before['seed']
        if before['name']!='control0-all' or before['seed']!=after['seed']:
            raise ValueError('missing replay control')
        for item in (before, after):
            item['eval'].pop('evaluation_seconds')
        if (before['eval']!=after['eval'] or checksum(bank/f'control0-all-{seed}.jsonl.zst')!=
                checksum(dest/f'control4-all-{seed}.jsonl.zst')):
            raise ValueError('clock control failed regrade')
    summary = {}
    for i,c in enumerate(cases):
        g = c[0]
        fixed = cohort(root, f'{g}{n}-ref','all')
        other = cohort(root, ('b' if g=='a' else 'a')+f'{n}-ref','all')
        clock = cohort(root, f'{g}{n}-ref')
        rows = []
        for s in scores[2*i:2*i+2]:
            e = s['eval']
            gains = {p['seat']: p['gain'] for p in e['seats']}
            if len(gains)!=n or abs(sum(gains.values())-e['nash_conv'])>1e-10:
                raise ValueError('seat accounting')
            f = dest/f"{s['name']}-{s['seed']}.jsonl.zst"
            rows.append(dict(seed=s['seed'], conv=e['nash_conv']/n, held=e['held_nash_conv']/n,
                             worst=max(gains.values()), gains=gains, sha256=checksum(f),
                             clock=gaps(f,clock), other=gaps(f,other), **gaps(f,fixed)))
        summary[c] = dict(steps=docs[i]['steps'], training=docs[i]['time']['seconds'],
                          classes={p:len(row[2]) for p,row in fixed.items()},boards=rows)
        print(name,c,{k:round(mean(x[k] for x in rows),5) for k in ('conv','held','absolute','signed','seat_bias')})
    result['matched'] = summary
    (dest/'result.json').write_text(json.dumps(result, indent=1, allow_nan=False)+'\n',encoding='utf-8')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','root','out'):
        p.add_argument(key,type=Path)
    p.add_argument('banks',nargs='+')
    args = p.parse_args()
    for name in args.banks:
        measure(args.binary,args.cache,args.root,args.out,name)


if __name__=='__main__':
    main()
