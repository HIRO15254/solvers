"""Only score missing strategies. Keep the six-player game, training and continuations unchanged."""
from argparse import ArgumentParser
import json
from pathlib import Path

from bank_replay import replay
from ordered_train import inputs,load,write
from policy_curve import transform
from reduced_reply import propose
from screen import checksum


def run(a):
    root=a.out/a.g
    root.mkdir(parents=True)
    src=a.study/'study69/G'
    bank=src/'bank'
    folder=src/a.g
    ref=a.records/'transfer-G.json'
    prior=load(ref)
    t=prior['training']['ab'.index(a.g)]
    locked=load(a.records/'pure-transfer-G.json')
    cfg=load(folder/'trial.json')
    fixed=folder/'pf-all.json'
    if (checksum(ref)!=locked['source'] or inputs(folder)!=inputs(bank) or checksum(fixed)!=t['mass']['before'] or
            checksum(folder/'training.jsonl.zst')!=t['mass']['signals'] or checksum(a.binary)!=locked['bank']['binary'] or
            any(cfg[k]!=t['training'][k] for k in ('config','seed','steps','prefix')) or cfg['steps']!=32):
        raise ValueError('different study or game')
    pure=root/'pure.json'
    state=propose(folder,cfg['steps'],[pure],['pure'])['pure']
    if a.g=='a' and state['after']!=locked['bank']['profiles'][0]:
        raise ValueError('failed to reproduce the six-seat paired correction')
    doc=load(pure)
    change=transform(doc,'redistribute')
    target=root/'both.json'
    target.write_text(json.dumps(doc,allow_nan=False,separators=(',',':')),encoding='utf-8')
    receipt=dict(seed=cfg['seed'],steps=cfg['steps'],base=checksum(fixed),pure=state,adjust=change,both=checksum(target))
    write(root/'training.json',receipt)
    print('SIX_ADJUSTED',a.g,state['changed'],change,flush=True)
    paths=[target] if a.g=='a' else [fixed,target]
    result=replay(a.binary,a.cache,bank,root/'prices',paths,seed=locked['bank']['eval_seed'])
    if any(locked['bank'][k]!=result[k] for k in ('binary','sha256','eval_seed','eval_boards','threads')):
        raise ValueError('different replay bank')
    write(root/'prices.json',result)
    print('SIX_REPLAY',a.g,result['wall'],[round(x['eval']['nash_conv']/6,5) for x in result['scores']],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records','out'):
        p.add_argument(key,type=Path)
    p.add_argument('g',choices='ab')
    run(p.parse_args())
