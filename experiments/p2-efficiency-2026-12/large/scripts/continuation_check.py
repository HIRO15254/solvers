"""Check completion against reach, not a guess that uniform probabilities mean no visits."""
from argparse import ArgumentParser
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean
import tomllib

from compare import COMBOS, Document
from continuation_run import ARMS
from screen import checksum
from sync_validate import hu
from sync_report import rfi_rows, weighted


def profiles(folder, name):
    with (folder/f'pf-{name}.json').open(encoding='utf-8') as f:
        return {tuple(r['path']):r for r in Document(f).nodes()}


def verify_rows(folder, r):
    all_pf, tail, completed = (profiles(folder, k) for k in ('all','recent','complete'))
    if not all_pf.keys()==tail.keys()==completed.keys():
        raise ValueError('changed PF decisions')
    changed=0
    for path,row in tail.items():
        p=row['actor']
        prior=[]
        for i,label in enumerate(path):
            parent=tail[path[:i]]
            if parent['actor']==p:
                prior.append((parent['probabilities'],parent['actions'].index(label)))
        for c,(a,b,d) in enumerate(zip(all_pf[path]['probabilities'],row['probabilities'],completed[path]['probabilities'],strict=True)):
            missing=any(x[c][j]==0 for x,j in prior)
            if d!=(a if missing else b):
                raise ValueError(f'wrong completion {path} {c}')
            changed+=b!=d
    # For HU, each restored cell must exactly match a saved accumulator, and any
    # already positive action retains its entire original value, with no mixing.
    restored=0
    for (k,a),(j,b),(h,d) in zip(*(hu(folder,label) for label in ('all','recent','complete')),strict=True):
        if not k==j==h:
            raise ValueError('layout mismatch')
        for full,recent,out in zip(a,b,d,strict=True):
            if out!=recent:
                if recent!=0 or full!=out:
                    raise ValueError('changed observed action')
                restored+=1
    if r['window']==r['steps']:
        if changed or restored:
            raise ValueError('full window must be a no-op')
        for seed in (r['eval_seed'],r['eval_seed']+1):
            if len({checksum(folder/f'{key}-{seed}.jsonl.zst') for key in r['scores']})!=1:
                raise ValueError('whole-window action values changed')
    elif not changed or not restored:
        raise ValueError('no exercised completion')
    if r['hu_coverage']['all']!=r['hu_coverage']['complete']:
        raise ValueError('missing observations after completion')
    return dict(changed_pf_rows=changed,restored_hu_slots=restored)


def prices(folder,r):
    base=rfi_rows(folder/f"all-all-{r['eval_seed']}.jsonl.zst")
    tail=rfi_rows(folder/f"recent-recent-{r['eval_seed']}.jsonl.zst")
    result={}
    for key in r['scores']:
        records=[]
        for seed in (r['eval_seed'],r['eval_seed']+1):
            target=rfi_rows(folder/f'{key}-{seed}.jsonl.zst')
            extra=defaultdict(list)
            for p,row in base.items():
                a=row['actions'].index('raise-to:3')
                for c,n in enumerate(COMBOS):
                    prob=row['probabilities'][c][a]
                    q=tail[p]['probabilities'][c][a]
                    ev=target[p]['ev'][c]
                    delta=ev[a]-ev[1-a]
                    item=(delta,n*prob*(1-prob))
                    if .1<=prob<=.9:
                        extra['mixed'].append(item)
                    extra['inactive' if q==0 else 'live'].append(item)
            record={}
            for tag,items in extra.items():
                ev,w=zip(*items)
                record[tag]=dict(count=len(w),signed=weighted(ev,w),absolute=weighted(list(map(abs,ev)),w))
            records.append(record)
        result[key]=records
    return result


def matched(root,rec,bank):
    # Lock the cohort before grading. The same reference hands and weights
    # are used for both independent banks, never the bank's own range.
    record=rec[bank]
    label_to_index={'/'.join(v):i for i,v in enumerate(record['compare'])}
    result={}
    for group in ('a','b'):
        for policy in ('all','clock'):
            ref=profiles(root/(group+'-early'),policy)[()]
            a=ref['actions'].index('raise-to:3')
            weights={c:COMBOS[c]*p*(1-p) for c,row in enumerate(ref['probabilities'])
                     if .1<=(p:=row[a])<=.9}
            if not weights:
                raise ValueError('empty baseline cohort')
            for arm in ARMS:
                label=f'{group}-{arm}/{policy}'
                i=label_to_index[label]
                pairs=[]
                for seed in (record['eval_seed'],record['eval_seed']+1):
                    row=rfi_rows(root/bank/f'control{i}-all-{seed}.jsonl.zst')[0]
                    if row['actions']!=ref['actions'] or row['path']:
                        raise ValueError('expected a common BTN root')
                    values=[row['ev'][c][a]-row['ev'][c][1-a] for c in weights]
                    pairs.append(dict(signed=weighted(values,weights.values()),
                                      absolute=weighted(list(map(abs,values)),weights.values()),
                                      inactive=sum(row['probabilities'][c][a]==0 for c in weights)))
                result[label]=dict(classes=len(weights),boards=pairs)
    return result


def factorial(root, rec):
    result={}
    for bank in ('frozen','dense'):
        scores=rec[bank]['scores']
        for source in ('a','b'):
            for policy in ('all','clock'):
                rows={arm:scores[f'{source}-{arm}/{policy}'] for arm in ARMS}
                effects={}
                for metric in ('conv','held','signed','absolute','median','fixed_absolute'):
                    x,y,z,w=[mean(rows[k][metric]) for k in ('early','more','later','both')]
                    effects[metric]=dict(early=x,more=y,later=z,both=w,sample=((y-x)+(w-z))/2,
                                         refresh=((z-x)+(w-y))/2,interaction=w-y-z+x)
                result[f'{bank}/{source}/{policy}']=effects
    for g in ('a','b'):
        for arm,(samples,until) in ARMS.items():
            r=rec[g+'-'+arm]
            cfg=tomllib.loads((root/r['case']/'input.toml').read_text(encoding='utf-8'))['solver']['values']['solve']
            times=[int(s.split()[2]) for s in r['tables'] if s.startswith('TABLE 2 ')]
            if (cfg['value_deals'],cfg['refresh_until'])!=(samples,until) or times!=[1,*range(8,until+1,8)]:
                raise ValueError('different sample or refresh intervention')
    return result


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('report',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--factorial',action='store_true')
    args=parser.parse_args()
    rec=json.loads(args.report.read_text(encoding='utf-8'))
    results={}
    for k,r in rec.items():
        if r['complete']:
            folder=args.root/k
            results[k]=dict(**verify_rows(folder,r),cohorts=prices(folder,r))
            print(k,results[k]['changed_pf_rows'],results[k]['restored_hu_slots'])
    if args.factorial:
        results['effects']=factorial(args.root,rec)
        results['matched']={bank:matched(args.root,rec,bank) for bank in ('frozen','dense')}
    args.out.write_text(json.dumps(results,allow_nan=False,indent=1)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
