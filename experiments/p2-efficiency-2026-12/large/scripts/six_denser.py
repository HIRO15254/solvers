"""Hold the six-seat bank and PF pair fixed. Increase the board count to 24 per block."""
from argparse import ArgumentParser
from pathlib import Path

from bank_replay import replay
from ordered_train import load,write
from screen import checksum


def run(a):
    proof=load(a.records/'six-effect.json')
    source=a.study/'study69/G'
    external=source/'bank'
    ref=proof['bank']
    cfg=load(external/'trial.json')
    control=proof['training'][0]
    folder=a.out/a.mode
    bank=folder/'bank'
    if (cfg['seed']!=ref['seed'] or cfg['eval_boards']!=8 or cfg['arm']!='base' or cfg['mode']!='single' or
            control['seed']!=1603 or checksum(a.binary)!=ref['binary']):
        raise ValueError('unexpected study')
    path=source/'a/pf-all.json' if a.mode=='base' else a.six/'a/both.json'
    if checksum(path)!=control[a.mode]:
        raise ValueError('different strategy')
    if a.task=='replay':
        bank.mkdir(parents=True)
        for name,value in ref['sha256'].items():
            p=external/name
            if checksum(p)!=value:
                raise ValueError('changed frozen game')
            if name=='input.toml':
                before=p.read_bytes()
                if before.count(b'eval_boards = 8\n')!=1:
                    raise ValueError('unexpected board count')
                (bank/name).write_bytes(before.replace(b'eval_boards = 8\n',b'eval_boards = 24\n'))
            else:
                (bank/name).hardlink_to(p)
        meta={k:cfg[k] for k in ('case','seed','arm','mode','first','prefix','threads','window','eval_seed')}
        meta.update(config=checksum(bank/'input.toml'),eval_boards=24,parent=checksum(external/'trial.json'))
        write(bank/'trial.json',meta)
        prices=replay(a.binary,a.cache,bank,folder/'prices',[path],seed=71400)
        write(folder/'prices.json',prices)
    x=load(folder/'prices.json')
    if (x['eval_seed']!=71400 or x['eval_boards']!=24 or x['profiles']!=[control[a.mode]] or
            x['binary']!=ref['binary'] or x['threads']!=ref['threads'] or
            any(x['sha256'][k]!=v for k,v in ref['sha256'].items() if k!='input.toml') or
            (bank/'input.toml').read_bytes().replace(b'eval_boards = 24\n',b'eval_boards = 8\n')!=(external/'input.toml').read_bytes()):
        raise ValueError('changed replay inputs')
    print('DENSE_SIX',a.mode,x['wall'],[t['eval']['nash_conv']/6 for t in x['scores']],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','study','records','six','out'):
        p.add_argument(name,type=Path)
    p.add_argument('mode',choices=('base','both'))
    p.add_argument('task',choices=('replay','score'))
    run(p.parse_args())
