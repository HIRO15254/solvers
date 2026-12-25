"""Compare two six-seat replay draws with the original in-training evaluation."""
import argparse
from pathlib import Path

from bank_replay import replay
from ordered_train import load,write
from screen import checksum


def verify(binary,cache,src,dest):
    bank=src/'bank'
    ref=load(bank/'trial.json')
    if ref['seats']!=6 or ref['compare'][0]!=['a','all']:
        raise ValueError('not the six-seat transfer bank')
    data=replay(binary,cache,bank,dest,[src/'a/pf-all.json'])
    checks={}
    for x,y in zip(data.pop('scores'),ref['scores'][2:4],strict=True):
        for item in (x,y):
            if item['eval'].pop('evaluation_seconds')<=0:
                raise ValueError('missing timer')
        if x!=y:
            raise ValueError('different original scores')
        name=f"control0-all-{x['seed']}.jsonl.zst"
        checks[name]=checksum(dest/name)
        if checks[name]!=checksum(bank/name):
            raise ValueError('different per-action prices or reaches')
    return dict(data,checks=checks)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','src','dest','output'):
        p.add_argument(key,type=Path)
    args=p.parse_args()
    write(args.output,verify(args.binary,args.cache,args.src,args.dest))
