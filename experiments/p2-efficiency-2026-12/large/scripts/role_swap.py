"""Diagnostic policy hybrids, not a faster solver. Keep the blind-only branch fixed first."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

from bank_replay import replay
from planes_check import cohort, gaps
from screen import checksum


SWAPS = {'opener': {'open', 'again'}, 'response': {'reply'}, 'raised': {'open', 'again', 'reply'}}


def hybrid(root, out, g, n):
    ref, alt = [json.loads((root/f'{g}{n}-{arm}'/'pf-all.json').read_bytes()) for arm in ('ref', 'forget')]
    first = {tuple(r['path']):r for r in ref['nodes']}
    if len(first)!=len(ref['nodes']):
        raise ValueError('duplicated node')
    groups = []
    for r,s in zip(ref['nodes'], alt['nodes'], strict=True):
        if any(r[k]!=s[k] for k in ('path','actor','actions')):
            raise ValueError('tree mismatch')
        path = tuple(r['path'])
        i = next((i for i,x in enumerate(path) if x!='fold'),len(path))
        head = first[path[:i]]
        if head['actions']==['check','raise-to:3']:
            groups.append('blinds')
        elif head['actions']==['fold','raise-to:3']:
            if i<len(path) and path[i]!='raise-to:3':
                raise ValueError('unexpected open')
            groups.append('open' if i==len(path) else 'again' if head['actor']==r['actor'] else 'reply')
        else:
            raise ValueError('unknown initial menu')
    counts = Counter(groups)
    if counts['open']!=n-2 or len(counts)!=4:
        raise ValueError('incomplete partition')
    for label, keys in SWAPS.items():
        nodes = [b if k in keys else a for a,b,k in zip(ref['nodes'],alt['nodes'],groups,strict=True)]
        (out/f'{g}{n}-{label}.json').write_text(json.dumps({**ref,'nodes':nodes},separators=(',',':'),allow_nan=False),encoding='utf-8')
    return counts


def run(binary, cache, root, endpoints, out, n):
    work = out/str(n)
    work.mkdir(parents=True)
    counts = [hybrid(root,work,g,n) for g in 'ab']
    if counts[0]!=counts[1]:
        raise ValueError('different role counts')
    cases = [(g,label) for g in 'ab' for label in SWAPS]
    result = dict(groups=counts[0],banks={})
    for kind in ('frozen', 'dense'):
        name = f'{kind}{n}-handoff'
        old = json.loads((endpoints/name/'result.json').read_bytes())
        files = [work/f'{g}{n}-{label}.json' for g,label in cases]
        for g in 'ab':
            for arm in ('ref','forget'):
                if checksum(root/f'{g}{n}-{arm}'/'pf-all.json')!=old['profiles'][2*int(g=='b')+int(arm=='forget')]:
                    raise ValueError('different profile')
        dest = work/kind
        data = replay(binary,cache,root/name,dest,files)
        if any(data[k]!=old[k] for k in ('eval_seed','eval_boards','sha256','binary','threads')):
            raise ValueError('different continuation')
        scores = data.pop('scores')
        matched = {k:v['boards'] for k,v in old['matched'].items()}
        for i,(g,label) in enumerate(cases):
            base = f'{g}{n}-ref'
            fixed = cohort(root,base,'all')
            rows = []
            for j,s in enumerate(scores[i*2:i*2+2]):
                e = s['eval']
                path = dest/f"{s['name']}-{s['seed']}.jsonl.zst"
                vals = gaps(path,fixed)
                gains = {str(p['seat']):p['gain'] for p in e['seats']}
                if len(gains)!=n or abs(sum(gains.values())-e['nash_conv'])>1e-10:
                    raise ValueError('seat accounting')
                if s['seed']!=matched[base][j]['seed']:
                    raise ValueError('wrong boards')
                rows.append(dict(seed=s['seed'],conv=e['nash_conv']/n, held=e['held_nash_conv']/n,
                                 gains=gains,worst=max(gains.values()),sha256=checksum(path),**vals))
            matched[f'{g}{n}-{label}'] = rows
        for g in 'ab':
            for a,b in zip(matched[f'{g}{n}-raised'],matched[f'{g}{n}-forget'],strict=True):
                if any(a[k]!=b[k] for k in ('absolute','signed','seat_bias')):
                    raise ValueError('blind-only decisions changed RFI prices')
        data['matched'] = matched
        result['banks'][kind] = data
        for arm in ('ref',*SWAPS,'forget'):
            rows = [r for g in 'ab' for r in matched[f'{g}{n}-{arm}']]
            print(kind,n,arm,[round(mean(x[k] for x in rows),5) for k in ('conv','held','absolute','signed')])
    (work/'result.json').write_text(json.dumps(result,indent=1,allow_nan=False)+'\n',encoding='utf-8')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','root','endpoints','out'):
        p.add_argument(key,type=Path)
    p.add_argument('n', type=int, choices=(3,4))
    args = p.parse_args()
    run(**vars(args))


if __name__=='__main__':
    main()
