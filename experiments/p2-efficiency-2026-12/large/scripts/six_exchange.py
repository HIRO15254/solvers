"""Reprice only the six-player overlay using the 24-board deal pairs of the controls."""
from argparse import ArgumentParser
from pathlib import Path

from bank_replay import replay
from ordered_train import inputs,load,write
from overlay_inversions import store,swap
from screen import checksum
from six_effect import ESTIMATORS,KEYS,parse,summarize
from sync_report import rows
from transfer_scores import cohort


MODES=('all','both','overlay')


def run(a):
    bank=a.study/'study114/base/bank'
    src=a.study/'study69/G'
    root=a.out
    ref=a.records/'six-control.json'
    history=load(ref)
    if any(checksum(a.records/k)!=v for k,v in history['sources'].items()):
        raise ValueError('control archive changed')
    first=load(a.records/'six-early.json')['trial']
    trials=load(a.records/'confirmed-rfi-G.json')['training']
    if (first['binary']!=checksum(a.binary) or first['seed']!=1623 or first['eval_boards']!=24 or
            history['seeds']!=[71400,71510] or any(checksum(bank/k)!=v for k,v in first['sha256'].items())):
        raise ValueError('different evaluation setup')
    fixed=[cohort(src/g/'pf-all.json','raise-to:3') for g in 'ab']
    training=[]
    for i,g in enumerate('ab'):
        t=trials[i]
        folder=root/g
        q=src/g
        log=q/'training.jsonl.zst'
        candidate=folder/'overlay.json'
        base=a.study/f'study113/{g}/both.json'
        cfg=load(q/'trial.json')
        if (t['seed']!=1603+10*i or cfg['seed']!=t['seed'] or cfg['steps']!=32 or cfg['window']!=8 or inputs(q)!=inputs(bank) or
                checksum(base)!=t['both'] or checksum(log)!=t['history'] or checksum(q/'pf-all.json')!=t['base']):
            raise ValueError('different policy or history')
        if a.task==g:
            folder.mkdir(parents=True,exist_ok=True)
            doc=load(base)
            signals={tuple(v['path']):v for v in rows(log)}
            if len(doc['nodes'])!=4635 or any(sum(x.startswith('raise-to:') for x in p)>2 for p in signals):
                raise ValueError('not the intended game or history')
            info=swap(doc,signals)
            info.update(seed=t['seed'],overlay=store(doc,candidate),both=t['both'],history=t['history'],base=t['base'])
            write(folder/'policy.json',info)
            print('SIX_SWAP',t['seed'],info,flush=True)
            replayed=replay(a.binary,a.cache,bank,folder/'prices',[candidate],seed=history['seeds'][i])
            write(folder/'prices.json',replayed)
        if a.task!='score' and a.task!=g:
            continue
        info=load(folder/'policy.json')
        if info['overlay']!=checksum(candidate) or any(info[k]!=t[k] for k in ('base','both','history','seed')):
            raise ValueError('different transfer')
        training.append(info)
        panel=history['data'][i]
        trial=dict(first,eval_seed=history['seeds'][i])
        panel.update(parse(folder/'prices',folder/'prices.json',trial,fixed,i,{'overlay':info['overlay']}))
        for j in range(2):
            for method in ESTIMATORS:
                x=panel['all'][j][method]['seat']
                y=panel['overlay'][j][method]['seat']
                if {str(s) for s in y}!=set(x) or any(x[str(s)][k]!=u[k] for s,u in y.items() for k in ('weight','classes')):
                    raise ValueError('fixed hands differ')
        for method in ESTIMATORS:
            print('SIX_EXCHANGE',g,method,[[round(v[k],7) for k in KEYS] for v in [summarize([panel],method,m) for m in MODES]],flush=True)
    if a.task=='score':
        for method,v in history['summary'].items():
            for m in MODES:
                s=summarize(history['data'],method,m)
                if m!='overlay' and s!=v[m]:
                    raise ValueError('different aggregate')
                v[m]=s
        history.update(training=training,reference=checksum(ref),bank=first)
        write(a.records/'six-exchange.json',history)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('task',choices=('a','b','score'))
    run(p.parse_args())
