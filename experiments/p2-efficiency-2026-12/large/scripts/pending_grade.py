"""Independent paired scoring for the residual export. Re-run one reference for replay equivalence."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from rebank import SEEDS,LABELS,MODES,load,write,checksum,paths,opener,rows,measure,select


def grade(a,c,label):
    _,game,old=paths(a.study,c)
    root=a.study/'study148'/c
    output=root/label
    new=a.study/'study147'/c/'bank'
    banks={'old':old,'new':new}
    ref=load(a.records/f'rebank-{c}.json')
    first=load(a.records/f'ahead-flow-{c}.json')
    expected=first['bank']['sha256'] if label=='old' else ref['hashes']
    bank=banks[label]
    files=[root/g/'pf-residual.json' for g in 'ab']+[a.study/'study146'/c/'a.json']
    trainees=[load(a.records/f'pending-residual-{c}-{g}.json') for g in 'ab']
    if ([checksum(p) for p in files]!=[t['out'] for t in trainees]+[first['training'][0]['result']] or
            any(checksum(bank/f)!=v for f,v in expected.items()) or checksum(a.binary)!=first['bank']['binary'] or
            ref['control']!=checksum(a.records/f'ahead-flow-{c}.json')):
        raise ValueError('source changed')
    if not a.saved:
        write(root/f'{label}.json',replay(a.binary,a.cache,bank,output,files,seed=ref['draw']))
    raw=load(root/f'{label}.json')
    if (raw['profiles']!=[checksum(p) for p in files] or raw['eval_seed']!=ref['draw'] or
            raw['binary']!=checksum(a.binary) or raw['eval_boards']!=ref['eval_boards'] or
            any(raw['sha256'][f]!=v for f,v in expected.items())):
        raise ValueError('different bank or draw')
    # Check the same candidate from 146/147 including every stored action price.
    anchor=a.study/'study146'/c/'prices' if label=='old' else new
    control=ref['samples'][label]['ahead']
    scores={(s['name'],s['seed']):s['eval'] for s in raw.pop('scores')}
    for i,d in enumerate((ref['draw'],ref['draw']+1)):
        check=scores['control2-all',d]
        if (check['nash_conv']/game.seats!=control[i]['conv'] or check['held_nash_conv']/game.seats!=control[i]['held'] or
                checksum(output/f'control2-all-{d}.jsonl.zst')!=checksum(anchor/f'control{MODES.index("ahead")}-all-{d}.jsonl.zst')):
            raise ValueError('replayed grade or action values differ')
    samples=[]
    cohorts={k:select(p,game) for k,p in banks.items()}
    for j in range(2):
        for draw in (ref['draw'],ref['draw']+1):
            name=f'control{j}-all'
            e=scores[name,draw]
            prices={x['actor']:x for x in rows(output/f'{name}-{draw}.jsonl.zst') if opener(x)}
            gains={s['seat']:s['gain'] for s in e['seats']}
            if (len(gains)!=game.seats or abs(sum(gains.values())-e['nash_conv'])>1e-9 or
                    any(x['actions']!=['fold',f'raise-to:{game.opening}'] for x in prices.values())):
                raise ValueError('wrong evaluation')
            sample=dict(learner=j,draw=draw,conv=e['nash_conv']/game.seats,held=e['held_nash_conv']/game.seats,
                        worst=max(gains.values()),gains=gains)
            for k,fixed in cohorts.items():
                sample[k]=measure({s:prices[s] for s in fixed},fixed)
                for s,v in sample[k]['seat'].items():
                    prior=control[len(samples)][k]['seat'][str(s)]
                    if any(v[f]!=prior[f] for f in ('classes','weight')):
                        raise ValueError('hand selection changed')
            samples.append(sample)
    write(a.records/f'pending-grade-{c}-{label}.json',dict(case=c,bank=label,source=checksum(a.records/f'rebank-{c}.json'),
            replay=raw,samples=samples))
    print('RESIDUAL_EVAL',c,label,'vs next + distribution',
          [round(mean(x[k]-y[k] for x,y in zip(samples,control,strict=True)),7) for k in ('conv','held','worst')],
          [[round(mean(x[h][k]-y[h][k] for x,y in zip(samples,control,strict=True)),7) for k in ('absolute','bias')] for h in LABELS],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        for k in LABELS:
            grade(a,c,k)
