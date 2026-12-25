"""Test a change to the nuisance continuation, holding PFs, board draws and fixed hands constant."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from statistics import mean

from paired_grade import DRAWS,MODES,paths,load,checksum,write,report,rfi_rows,cohort,measure,FIELDS,spot,summary
from sync_run import trial


def original_price(study,c,ref,m,i,draw):
    if ref['reused'] and m=='shared':
        base=study/'study184'/c/'end-prices'
        index=2*i
    else:
        base=study/'study186'/c/'end'
        modes=MODES[1:] if ref['reused'] else MODES
        index=i*len(modes)+modes.index(m)
    return base/f'control{index}-all-{draw}.jsonl.zst'


def run(a,c):
    _,game,selector=paths(a.study,c)
    opening=f'raise-to:{game.opening}'
    fixed=selector/'pf-all.json'
    root=a.study/'study187'/c
    bank=root/'bank'
    old=a.study/'study178'/c/'bank'
    prior=load(old/'trial.json')
    source=a.records/f'menu-transfer-{c}.json'
    saved=load(source)
    draw=DRAWS[c]
    if (checksum(old/'trial.json')!=saved['trial'] or saved['cohort']!=checksum(fixed) or
            any(checksum(old/k)!=v for k,v in saved['bank'].items())):
        raise ValueError('wrong reference continuation')
    files=[a.study/'study186'/c/g/m/'pf-all.json' for g in 'ab' for m in MODES]
    records=[a.records/f'paired-train-{c}-{g}.json' for g in 'ab']
    trained=list(map(load,records))
    seeds=[t['seed'] for t in trained]+[prior['seed'],load(selector/'trial.json')['seed'],draw,draw+1]
    if (len(set(seeds))!=len(seeds) or any(t['binary']!=checksum(a.binary) for t in trained) or
            [checksum(f) for f in files]!=[t['runs'][m]['hashes']['pf-all.json'] for t in trained for m in MODES]):
        raise ValueError('reused seed, solver change or PF mismatch')
    text=(old/'input.toml').read_text(encoding='utf8')
    if a.stage=='train':
        root.mkdir(parents=True)
        for i,f in enumerate(files):
            (root/f'pf-{i}.json').hardlink_to(f)
        os.environ.update(ACTIVE_ROWS='full',PAIR_BOARDS='separate')
        for key in ('SYNC_PLANES','SYNC_INITIAL','SYNC_MATCH','SIBLING'):
            os.environ.pop(key,None)
        trial(a.binary,root,'bank',game.seats,prior['steps'],prior['boards'],prior['eval_boards'],prior['first'],prior['seed'],
              prior['window'],'single',arm='base',eval_seed=draw,threads=prior['threads'],make_fixture=lambda *_:text,
              compare=[('.',str(i)) for i in range(len(files))])
    t=load(bank/'trial.json')
    if (t['binary']!=checksum(a.binary) or any(t[k]!=prior[k] for k in ('seed','boards','steps','first','prefix','arm','mode',
            'threads','config','eval_boards','window','variant')) or t['eval_seed']!=draw or
            t['compare']!=[['.',str(i)] for i in range(len(files))] or
            any(checksum(root/f'pf-{i}.json')!=checksum(f) for i,f in enumerate(files))):
        raise ValueError('different continuation protocol')
    marks=[s.split()[1:] for s in (bank/'stderr.log').read_text(encoding='utf8').splitlines() if s.startswith('PAIRED ')]
    if (len(marks)!=prior['steps'] or any(v[:4]!=[str(i),'separate','Stratified',str(prior['boards'])] or v[4]==v[5]
                                       for i,v in enumerate(marks,1))):
        raise ValueError('not fully separated')
    hashes={k:checksum(bank/k) for k in saved['bank']}
    changes=[k for k,v in hashes.items() if v!=saved['bank'][k]]
    if 'hu-all.bin.zst' not in changes or not set(changes)<={'hu-all.bin.zst','pf-all.json','frozen-tables.bin'}:
        raise ValueError('unchanged HU or unexpected input change')
    panel=report(root,game,t,modes=MODES,fixed_paths=[fixed,fixed])['paired']
    original=a.records/f'paired-end-{c}.json'
    if not original.exists() and a.stage=='train':
        print('SAVED',c,'alternative prices ready; collect after reference',flush=True)
        return
    ref=load(original)
    if (ref['training']!=[checksum(r) for r in records] or ref['bank']['eval_seed']!=draw or
            ref['bank']['eval_boards']!=t['eval_boards'] or ref['bank']['sha256']!=saved['bank']):
        raise ValueError('different PF training, draws or reference continuation')
    selectors={name:cohort(b/'pf-all.json',opening) for name,b in [('regular',old),('separated',bank)]}
    cross=[]
    for g in 'ab':
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('wrong selector')
        cross.append(cohort(other,opening))
    baseline=ref['paired']
    for m in MODES:
        for row,control in zip(panel[m],baseline[m],strict=True):
            i=row['learner']
            p=bank/f"control{3*i+MODES.index(m)}-all-{row['draw']}.jsonl.zst"
            q=original_price(a.study,c,ref,m,i,row['draw'])
            if (checksum(q)!=control['prices'] or i!=control['learner'] or row['draw']!=control['draw']):
                raise ValueError('wrong original price')
            row.pop('other')
            row.update(prices=checksum(p),bb=summary(spot(p,c)['ev']))
            for source_path,entry in [(p,row),(q,control)]:
                prices=rfi_rows(source_path)
                entry.update({k:measure(prices,v) for k,v in selectors.items()})
                if source_path==p:
                    entry['cross']=measure(prices,cross[1-i])
            for name in ('fixed','cross','regular','separated'):
                left,right=[x if name=='fixed' else x[name] for x in (row,control)]
                if ({str(s):(v['classes'],v['weight']) for s,v in left['seat'].items()}!=
                        {str(s):(v['classes'],v['weight']) for s,v in right['seat'].items()}):
                    raise ValueError('different hand selection')
    result=dict(case=c,seed=t['seed'],boards=t['boards'],steps=t['steps'],eval_boards=t['eval_boards'],draw=draw,
                solver=t['binary'],wall=t['wall'],trial=checksum(bank/'trial.json'),reference=checksum(original),
                source=checksum(source),changes=changes,bank=hashes,regular=baseline,separated=panel)
    dest=a.records/f'paired-bank-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('holdout receipt changed')
    else:
        write(dest,result)
    for label,data in [('regular',baseline),('separated',panel)]:
        for i in (0,1):
            for m in MODES[1:]:
                pair=[(x,y) for x,y in zip(data[m],data['shared'],strict=True) if x['learner']==i]
                print('BANK',c,label,i,m,[round(mean(x[k]-y[k] for x,y in pair),5) for k in FIELDS],
                      'other abs',[round(mean(x[k]['absolute']-y[k]['absolute'] for x,y in pair),5)
                                   for k in ('cross','regular','separated')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('train','collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
