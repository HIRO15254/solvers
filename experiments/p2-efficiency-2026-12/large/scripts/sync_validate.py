"""Verify a paired study directory and split drift from moving the mixed-hand boundary."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import struct
import tomllib

import zstandard
from compare import COMBOS, Document
from screen import checksum
from sync_fixture import fixture
from sync_report import rfi_rows, weighted


def hu(directory, name):
    with zstandard.open(directory / f'hu-{name}.bin.zst','rb') as stream:
        fingerprint = stream.read(32)
        size, = struct.unpack('<Q',stream.read(8))
        if size == 0 or len(fingerprint)!=32:
            raise ValueError('no HU data')
        for _ in range(size):
            leaf, variant, n, count = struct.unpack('<4Q',stream.read(32))
            offsets = struct.unpack(f'<{n}Q',stream.read(8*n))
            if list(offsets)!=sorted(offsets) or offsets[-1]>count:
                raise ValueError('invalid offset range')
            yield (fingerprint,leaf,variant,offsets), struct.unpack(f'<{count}d',stream.read(8*count))
        if stream.read(1):
            raise ValueError('unexpected trailing data')


def validate_hu(directory, rec):
    if not (directory/'hu-all.bin.zst').exists():
        if rec.get('clock'):
            raise ValueError('missing HU checkpoint')
        return
    if rec['mode']=='single':
        slots=sum(len(row) for _,row in hu(directory,'all'))
    else:
        slots=0
        for (k,a),(key,b) in zip(hu(directory,'all'),hu(directory,'recent'),strict=True):
            if k!=key or not all(math.isfinite(x) and 0<=y<=x for x,y in zip(a,b,strict=True)):
                raise ValueError('inconsistent HU interval')
            slots+=len(a)
    if slots!=rec['time']['slots']:
        raise ValueError('HU slot count')


def cohorts(directory, rec):
    if rec['mode']=='single':
        return None
    def paired(tag):
        return [rfi_rows(directory/f"{tag}-{seed}.jsonl.zst") for seed in (rec['eval_seed'],rec['eval_seed']+1)]
    source = paired('all-all')
    target = paired('recent-recent')
    cells = defaultdict(list)
    for p,item in source[0].items():
        raise_index = item['actions'].index('raise-to:3')
        def price(pair,c):
            return sum(r[p]['ev'][c][raise_index] - r[p]['ev'][c][1-raise_index] for r in pair)/2
        for c,n in enumerate(COMBOS):
            before = item['probabilities'][c][raise_index]
            after = target[0][p]['probabilities'][c][raise_index]
            row=(n*before*(1-before),price(source,c),price(target,c))
            cells['never_opens' if after==0 else 'still_opens'].append(row)
            if not 0.1<=before<=0.9:
                continue
            group='fold' if after<0.1 else 'open' if after>0.9 else 'mixed'
            cells[group].append(row)
            cells['all'].append(row)
    # Off-path action prices can include uniform play at subsequent decisions.
    # Check that directly against the exported strategy instead of inferring it
    # from a large negative EV or a zero first-in frequency.
    empty={}
    for p,row in target[0].items():
        a=row['actions'].index('raise-to:3')
        empty[p]=(row['path']+['raise-to:3'],[c for c,r in enumerate(row['probabilities']) if r[a]==0])
    total=uniform=0
    with (directory/'pf-recent.json').open(encoding='utf-8') as f:
        for r in Document(f).nodes():
            if r['actor'] not in empty:
                continue
            prefix,indices=empty[r['actor']]
            if r['path'][:len(prefix)]!=prefix:
                continue
            for c in indices:
                row=r['probabilities'][c]
                total+=1
                uniform+=max(row)==min(row)
    result={'unreached_descendants':{'uniform':uniform,'total':total}}
    for group,entries in cells.items():
        w,a,b=zip(*entries)
        result[group]=dict(classes=len(w),w=sum(w),before=weighted(a,w),after=weighted(b,w),
                           abs_before=weighted(list(map(abs,a)),w),abs_after=weighted(list(map(abs,b)),w))
    return result


def check(root, records):
    out={}
    pf=None
    for case,r in records.items():
        folder=root/case
        cfg=tomllib.loads((folder/'input.toml').read_text(encoding='utf-8'))
        if pf is None:
            pf=(cfg['tree'],cfg['economics'])
        if pf!=(cfg['tree'],cfg['economics']):
            raise ValueError('changed game parameters')
        if (r['time']['start'],r['time']['end'])!=(r['steps']-r['window']+1,r['steps']):
            raise ValueError('wrong interval')
        if 'clock' in r:
            a,b=r['clock'],r['over']
            if not (a['seconds']<=a['budget']<b['seconds'] and a['step']+1==b['step']):
                raise ValueError('non-adjacent training cut')
        if r['steps']==r['window'] and r['mode']!='single':
            for seed in (r['eval_seed'],r['eval_seed']+1):
                if len({checksum(folder/f'{k}-{seed}.jsonl.zst') for k in ('all-all','recent-recent','all-recent','recent-all')})!=1:
                    raise ValueError('window spanning all updates did not reproduce native rows')
        for other,policy in r['compare']:
            if r['steps']==r['window'] and r['mode']=='cross':
                if r['config']!=records[other]['config'] or checksum(folder/'pf-all.json')!=checksum(root/other/f'pf-{policy}.json'):
                    raise ValueError('round-trip control has a different policy')
                for k in ('conv','held','signed','absolute','median'):
                    if r['scores'][other+'/'+policy][k]!=r['scores']['all-all'][k]:
                        raise ValueError(f'round-trip mismatch: {k}')
                continue
            if records[other]['seed']==r['seed'] or abs(records[other]['eval_seed']-r['eval_seed'])<2:
                raise ValueError('not an independent continuation')
            if policy=='clock' and not (root/other/'pf-clock.json').is_file():
                raise ValueError('missing clock policy')
        validate_hu(folder,r)
        if c:=cohorts(folder,r):
            out[case]=c
        print('OK',case,len(r['scores']),'policies',c.get('all') if c else '')
    clocks=defaultdict(set)
    for r in records.values():
        if 'clock' in r:
            cfg=tomllib.loads((root/r['case']/'input.toml').read_text(encoding='utf-8'))
            if r.get('table_experiment'):
                table=cfg['solver']['values']['solve']
                del table['value_deals'],table['refresh_until']
            clocks[r['seats'],r['seed']].add((r['clock']['budget'],r['prefix'],json.dumps(cfg,sort_keys=True)))
    if any(len(group)!=1 for group in clocks.values()):
        raise ValueError('different prefix, non-experimental input, or time cap')
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('report',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--original',type=Path,help='original Large run.toml, local only')
    args=parser.parse_args()
    if args.original:
        original=tomllib.loads(args.original.read_text(encoding='utf-8'))
        for n in (3,4,6):
            small=tomllib.loads(fixture(n,16,4,16,4,0))
            a,b=(x['tree'] for x in (original,small))
            if a['params']!=b['params'] or a['script'].split('flop, turn, river')[0].strip()!=b['script'].split('flop, turn, river')[0].strip():
                raise ValueError('Large preflop script or overrides differ')
            if small['economics']!=original['economics'] or {**small['table'],'players':8}!=original['table']:
                raise ValueError('room rules differ')
    results=check(args.root,json.loads(args.report.read_text(encoding='utf-8')))
    args.out.write_text(json.dumps(results,indent=1,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
