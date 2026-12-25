"""Score the latest PF profile completed by each time limit on one independent HU + 3P bank."""
from argparse import ArgumentParser
from collections import defaultdict
import json
from pathlib import Path
import tomllib

from panel import grade, gap
from screen import checksum, movement


def matched_short(control,bank):
    # Only the training horizon, sample sizes and update schedule may differ.
    ref=tomllib.loads(bank.read_text(encoding='utf8'))
    src=tomllib.loads(control.read_text(encoding='utf8'))
    for group,keys in [('leaves',['first_pass_iterations','eval_boards']),
                       ('stop',['check_every','max_iterations']),
                       ('values.solve',['training_deals','value_deals','refresh_every','refresh_until'])]:
        x,y=src['solver'],ref['solver']
        for key in group.split('.'):
            x,y=x[key],y[key]
        for key in keys:
            del x[key],y[key]
    return src==ref


def select(root,records,fractions,horizon):
    groups=defaultdict(dict)
    for path in records:
        for rec in json.loads(path.read_bytes())['cases']:
            seed,arm=rec['seed'],rec['arm']
            data=groups[seed]
            if arm in data and rec!=data[arm]:
                raise ValueError('ambiguous arm')
            data[arm]=rec
    if not groups:
        raise ValueError('empty panel')
    for seed,variants in sorted(groups.items()):
        base=variants['base']
        if len(variants)<2:
            raise ValueError('no challenger')
        for arm,r in variants.items():
            if any(base[k]!=r[k] for k in ('config','prefix','eval_seed')):
                raise ValueError('mismatched first pass or game')
            points=r['points']
            if points[-1]['t']!=horizon or any(a['seconds']>=b['seconds'] or a['t']>=b['t'] for a,b in zip(points,points[1:])):
                raise ValueError('invalid trajectory')
            if checksum(root/f'{seed}-{arm}'/'input.toml')!=r['config']:
                raise ValueError('wrong configuration')
        for fraction in fractions:
            seconds=base['points'][-1]['seconds']*fraction
            for arm,r in variants.items():
                point=next((v for v in reversed(r['points']) if v['seconds']<=seconds),None)
                if not point:
                    raise ValueError('no complete milestone before time limit')
                path=root/f'{seed}-{arm}'/f"{point['t']}.json"
                if checksum(path)!=point['profile']:
                    raise ValueError('changed milestone')
                yield path,dict(seed=seed,arm=arm,fraction=fraction,limit=seconds,t=point['t'],
                                seconds=point['seconds'],profile=point['profile'],config=r['config'])


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('bank',type=Path)
    p.add_argument('records',nargs='+',type=Path)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--fractions',type=float,nargs='+',default=[.5,.75,1])
    p.add_argument('--seed',type=int,default=11971)
    p.add_argument('--boards',type=int,default=64)
    p.add_argument('--short',action='store_true',help='transfer 96-iteration controls to the same high-density bank')
    a=p.parse_args()
    root=a.records[0].parent
    if any(r.parent!=root for r in a.records) or not all(0<f<=1 for f in a.fractions):
        raise ValueError('match one experiment directory, using fractions of base time')
    proof=json.loads((a.bank/'scores.json').read_bytes())
    ref=a.bank/'2-512.json';checkpoint=a.bank/'run/checkpoint.mwckpt'
    if checksum(checkpoint)!=proof['checkpoint'] or checksum(ref)!=proof['rows'][0]['profile']:
        raise ValueError('changed bank')
    picks=list(select(root,a.records,a.fractions,96 if a.short else 256))
    if a.short:
        cfg=picks[0][0].parent/'input.toml'
        if (checksum(a.bank/'input.toml')!=proof['input'] or len({r['config'] for _,r in picks})!=1 or
                not matched_short(cfg,a.bank/'input.toml')):
            raise ValueError('different game or training abstraction')
    elif any(r['config']!=proof['control'] for _,r in picks):
        raise ValueError('incompatible sample')
    profiles=list(dict.fromkeys(path for path,_ in picks))
    scores=grade(a.binary,checkpoint,[ref,*profiles],['--seed',str(a.seed),'--eval-boards',str(a.boards)])
    error=gap(*scores[:2])
    if error>1e-10:
        raise ValueError('bank does not reproduce its own stored PF')
    def metrics(e):
        return dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(s['gain']for s in e['seats']),
                    aux=e['auxiliary_nash_conv']/3)
    lookup={path:dict(**metrics(e),tv=movement(ref,path)['tv'])for path,e in zip(profiles,scores[2:],strict=True)}
    report=dict(boards=a.boards,seed=a.seed,bank=proof['checkpoint'],binary=checksum(a.binary),
                reference=metrics(scores[0]),replay_error=error,rows=[])
    for path,row in picks:
        row.update(lookup[path]);report['rows'].append(row)
        print('AT_TIME',row['seed'],row['fraction'],row['arm'],row['t'],round(row['conv'],5),round(row['held'],5),flush=True)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(report,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    main()
