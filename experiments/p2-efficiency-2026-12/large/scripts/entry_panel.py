"""Replay both BB policies with identical HU play and each paired T3 continuation.

Only for the trusted, absolute-value, diagnostic-free table-truth.patch fixture
format. Replay of an unchanged table must match the native checkpoint first.
"""
import argparse
import json
import os
from pathlib import Path
from struct import pack
import tempfile

from panel import grade, gap
from screen import checksum


def uint(n):
    if not isinstance(n,int) or n<0:
        raise ValueError('invalid unsigned number')
    data=bytearray()
    while n>=128:
        data.append((n&127)|128)
        n>>=7
    data.append(n)
    return data


def encode(bank,changes):
    data=uint(len(bank))
    seen=set()
    for record in bank:
        node=record['node']
        if node in seen:
            raise ValueError('repeated terminal')
        seen.add(node)
        table=record['table']
        if not table or set(table)!={'active','folded','infosets','range_means','response'} or table['response'] is not None:
            raise ValueError('expected complete absolute tables without diagnostics')
        active=table['active']
        if node in changes:
            r,key=changes[node]
            if any(r[k]!=record[k]for k in ('path','active')):
                raise ValueError('different path or active seats')
            active=r[key]
        if len(active)!=3 or any(len(row)!=169 for row in active):
            raise ValueError('bad class shape')
        data.extend(b'\1\3')
        for row in active:
            data.extend(uint(len(row)))
            for x in row:
                data.extend(pack('<Bd',1,x))
        data.extend(uint(len(table['folded'])))
        for seat,ev in table['folded']:
            data.extend(uint(seat))
            data.extend(pack('<d',ev))
        # The checkpoint's infoset count and means are diagnostics; only
        # active and folded are consumed by the fixed-profile evaluation.
        data.extend(uint(table['infosets']))
        means=table['range_means']
        data.extend(uint(len(means)))
        data.extend(pack(f'<{len(means)}d',*means))
        data.append(0)
    if not seen.issuperset(changes):
        raise ValueError('missing replacement sites')
    return data


def score(a):
    bank=list(map(json.loads,a.bank.read_bytes().splitlines()))
    env=os.environ
    if any(k in env for k in ('PANEL_THREE','PANEL_VERIFY_FIRST','PANEL_TRAINING_SEEDS')):
        raise ValueError('unexpected panel override')
    base,trial=map(checksum,(a.base,a.trial))
    result=dict(binary=checksum(a.binary),checkpoint=checksum(a.checkpoint),base=base,trial=trial,bank=checksum(a.bank),cases=[])
    control=None
    with tempfile.TemporaryDirectory(dir=a.report.parent)as folder:
        tmp=Path(folder)/'selected.postcard'
        def run(changes,expected):
            nonlocal control
            tmp.write_bytes(encode(bank,changes))
            env['PANEL_THREE']=str(tmp.resolve())
            try:
                reference,old,new=grade(a.binary,a.checkpoint,[a.base,a.trial])
            finally:
                del env['PANEL_THREE']
            if control is None:
                if gap(reference,old)>1e-11:
                    raise ValueError('native evaluation does not match restored bank')
                control=reference
            elif gap(reference,control)>1e-11:
                raise ValueError('inconsistent HU replay')
            def seats(panel):
                rows=sorted(panel['seats'],key=lambda r:r['seat'])
                if [r['seat']for r in rows]!=list(range(len(rows))):
                    raise ValueError('seat order')
                return [[r['value'],r['gain']]for r in rows]
            before,after=seats(old),seats(new)
            gain=after[2][0]-before[2][0]
            if max(abs(gain-(before[2][1]-after[2][1])),abs(gain-expected))>1e-10:
                raise ValueError(('unexpected BB price',gain,expected))
            delta=[v[1]-u[1]for u,v in zip(before,after,strict=True)]
            print('ENTRY_REPLAY',len(changes),gain,delta,flush=True)
            return dict(old=before,new=after,delta=delta,bb=gain,table=checksum(tmp))
        old=json.loads(a.control.read_bytes())
        if old['profile']!=base or old['sources'][0]!=result['bank']:
            raise ValueError('different starting policy')
        result['saved']=run({},old['totals']['consensus']['gain'][0])
        for proof,report in a.cases:
            trial_case=json.loads(report.read_bytes())
            if (trial_case['base'],trial_case['trial'],trial_case['source'])!=(base,trial,checksum(proof)):
                raise ValueError('mismatched proof')
            rows=json.loads(proof.read_bytes())['rows']
            if len({r['node']for r in rows})!=len(rows):
                raise ValueError('duplicate site')
            item=dict(seed=trial_case['seed'],report=checksum(report))
            for name,tag in [('base','before'),('new','after')]:
                item[tag]=run({r['node']:(r,name)for r in rows},trial_case['totals'][tag])
            gain=item['after']['new'][2][0]-item['before']['old'][2][0]
            if abs(gain-trial_case['totals']['diagonal'])>1e-10:
                raise ValueError('diagonal did not match BB reaction')
            result['cases'].append(item)
    with a.report.open('x',encoding='utf8')as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for field in ('binary','checkpoint','base','trial','bank','control','report'):
        p.add_argument(field,type=Path)
    p.add_argument('--cases',type=Path,nargs=2,action='append',default=[])
    score(p.parse_args())
