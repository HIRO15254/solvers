"""Compare short full three-seat restarts with the same frozen continuation."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from blind_focus import baseline, branch, match
from extend_reuse import measure
from panel import grade, gap
from screen import checksum


def compare(a):
    ref=a.bank/'2-512.json'
    state=a.bank/'run/checkpoint.mwckpt'
    ref_tree=baseline(ref,3,button=True)
    match(ref_tree,baseline(a.initial,3,button=True))
    match(ref_tree,baseline(a.other,3,button=True))
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        files=[ref,a.initial,a.other]
        reports=[]
        proof=None
        common=None
        for folder in a.trials:
            doc=json.loads((folder/'result.json').read_bytes())
            plan=json.loads((folder/'plan.json').read_bytes())
            if (plan['seats']!=3 or plan['history']!=0 or plan['nodes']!=plan['focus'] or
                    plan['hu']!=len(doc['keep']) or doc['start']!='reference' or
                    doc['hu_age'] not in (0,512) or doc['iteration']!=a.t or
                    any(d['fallback_leaves'] or d['interrupted'] or d['solved_leaves']!=plan['three']
                        for d in doc['refresh'])):
                raise ValueError('not a complete three-seat restart')
            key=(plan,doc['seed'],doc['batch'],doc['boards'],doc['eval_seed'],doc['keep'])
            if common is None:
                common=key
            if common!=key:
                raise ValueError('different training conditions')
            if doc['hu_age']:
                src=json.loads((folder/'source.json').read_bytes())
                if (src['iteration']!=512 or src['bytes']!=plan['slots']*16 or
                        [r['terminal'] for r in src['leaves']]!=doc['keep'] or
                        sum(r['slots'] for r in src['leaves'])!=plan['slots'] or
                        (proof is not None and proof['leaves']!=src['leaves'])):
                    raise ValueError('different checkpoint content')
                proof=src
            elif (folder/'source.json').exists():
                raise ValueError('unexpected import')
            profile=folder/f'rows-{a.t}.json'
            rows=json.loads(profile.read_bytes())
            tree=branch(rows,3,button=True)
            match(ref_tree,tree)
            if list(ref_tree)!=list(tree):
                raise ValueError('decisions out of canonical order')
            file=Path(tmp)/f'{len(files)}.json'
            file.write_text(json.dumps(dict(format='p2-class-profile',version=1,nodes=rows),allow_nan=False),encoding='utf8')
            files.append(file)
            reports.append(dict(source=checksum(profile),trial=doc))
        os.environ['PANEL_VERIFY_FIRST']='1'
        scores=grade(a.reader,state,files,['--seed',str(a.seed),'--eval-boards',str(a.boards)])
        if gap(*scores[:2])!=0:
            raise ValueError('reference replay mismatch')
        for report,score in zip(reports,scores[4:],strict=True):
            report['fixed']=measure(score,3)
    return dict(seed=a.seed,boards=a.boards,reader=checksum(a.reader),checkpoint=checksum(state),
                plan=common[0],proof=proof,reference=checksum(ref),other=checksum(a.other),
                initial=checksum(a.initial),bank=measure(scores[0],3),base=measure(scores[2],3),
                alternative=measure(scores[3],3),reports=reports)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('reader',type=Path)
    p.add_argument('bank',type=Path)
    p.add_argument('initial',type=Path)
    p.add_argument('other',type=Path)
    p.add_argument('trials',nargs='+',type=Path)
    p.add_argument('--seed',type=int,default=53273)
    p.add_argument('--boards',type=int,default=32)
    p.add_argument('--t',type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    result=compare(args)
    with args.out.open('x',encoding='utf8') as out:
        json.dump(result,out,allow_nan=False,indent=2)
        out.write('\n')
    print('REPLAYED_CARRY',[(r['trial']['hu_age'],r['trial']['prior_until'],r['fixed'])for r in result['reports']])
