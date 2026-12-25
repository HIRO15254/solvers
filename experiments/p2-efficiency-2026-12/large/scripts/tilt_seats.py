"""Three-seat ablation of a precomputed cash-policy adjustment, no training."""
from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile

from panel import grade,gap
from screen import checksum


def hybrids(ref,new,root):
    a,b=(json.loads(p.read_bytes()) for p in [ref,new])
    if {n['actor']for n in a['nodes']}!={0,1,2}:
        raise ValueError('expected three seats')
    if any(any(x[k]!=y[k]for k in ('actor','path','actions'))for x,y in zip(a['nodes'],b['nodes'],strict=True)):
        raise ValueError('different game trees')
    paths=[ref]
    for mask in range(1,7):
        nodes=[y if mask&(1<<x['actor']) else x for x,y in zip(a['nodes'],b['nodes'],strict=True)]
        dest=root/f'seats-{mask}.json'
        dest.write_text(json.dumps(dict(a,nodes=nodes),separators=(',',':'),allow_nan=False),encoding='utf8')
        paths.append(dest)
    return [*paths,new]


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('bank',type=Path)
    p.add_argument('study',type=Path);p.add_argument('label');p.add_argument('--out',type=Path,required=True)
    p.add_argument('--seeds',type=int,nargs='+',default=[12061,12062]);p.add_argument('--boards',type=int,default=64)
    a=p.parse_args()
    proof=json.loads((a.study/'tilt.json').read_bytes());hashes={r['name']:r['hash']for r in proof['profiles']}
    ref=a.bank/'2-512.json';new=a.study/f'{a.label}.json';model=a.bank/'run/checkpoint.mwckpt'
    if (checksum(a.binary),checksum(model),checksum(ref),checksum(new))!=(proof['binary'],proof['checkpoint'],hashes['base'],hashes[a.label]):
        raise ValueError('different policy or checkpoint')
    meta=json.loads((a.bank/'run/run.json').read_bytes())['evaluation']
    names={s['seat']:s['position'] for s in meta['seats']}
    if any(s in {r['seed'] for r in proof['scores']}for s in a.seeds):
        raise ValueError('need fresh evaluation seeds')
    report=dict(study=checksum(a.study/'tilt.json'),label=a.label,boards=a.boards,scores=[])
    with tempfile.TemporaryDirectory(dir=a.out.parent)as tmp:
        paths=hybrids(ref,new,Path(tmp))
        report['profiles']=[checksum(p)for p in paths]
        for seed in a.seeds:
            scores=grade(a.binary,model,paths,['--seed',str(seed),'--eval-boards',str(a.boards)])
            if gap(scores[0],scores[1])>1e-10:
                raise ValueError('reference replay error')
            rows=[]
            for mask,e in enumerate(scores[1:]):
                changes=[names[i]for i in range(3)if mask&(1<<i)]
                seat={names[r['seat']]:r['gain']for r in e['seats']}
                rows.append(dict(mask=mask,changed=changes,conv=e['nash_conv']/3,held=e['held_nash_conv']/3,
                                 worst=max(seat.values()),seats=seat,aux=e['auxiliary_nash_conv']/3))
            for r in rows:
                print('SEATS',seed,r['mask'],*r['changed'],*[round(r[k],6)for k in ('conv','held','worst')],flush=True)
            report['scores'].append(dict(seed=seed,rows=rows))
    with a.out.open('x',encoding='utf8')as f:
        json.dump(report,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    main()
