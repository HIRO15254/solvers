"""Contrast a fixed-response calculation with recomputing all reach-dependent mappings.

Small games only. The bank is evaluated on its own boards. Substituting a
seat here can change HU bucket mappings unlike a saved PF best response.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from panel import grade,gap
from screen import checksum


def run(a,tmp):
    checkpoint=a.run/'checkpoint.mwckpt'
    record=json.loads((a.run/'run.json').read_bytes())
    if record['utilityUnit']!='BB':
        raise ValueError('cash only')
    seats=len(record['evaluation']['seats'])
    base=json.loads(a.base.read_bytes());files=[a.base]
    doc=dict(checkpoint=checksum(checkpoint),solution=checksum(a.run/'solution.mwsol'),binary=checksum(a.binary),
             reference=checksum(a.base),rows=[])
    for alt in a.others:
        p=json.loads(alt.read_bytes())
        if any(x[k]!=y[k]for x,y in zip(base['nodes'],p['nodes'],strict=True)for k in ('path','actor','actions')):
            raise ValueError('different PF tree')
        for seat in range(seats):
            path=tmp/f'{len(files)}.json'
            combined=dict(base,nodes=[y if x['actor']==seat else x for x,y in zip(base['nodes'],p['nodes'],strict=True)])
            with path.open('x',encoding='utf8')as stream:
                json.dump(combined,stream,separators=(',',':'),allow_nan=False)
            files.append(path)
    source,copy,*grades=grade(a.binary,checkpoint,files)
    error=gap(source,copy)
    if (error>1e-10 or abs(record['evaluation']['nash_conv']-source['nash_conv'])>1e-10
            or len(grades)!=seats*len(a.others)):
        raise ValueError('reference does not replay on saved boards')
    doc['error']=error
    for i,alt in enumerate(a.others):
        gain=[]
        for s in range(seats):
            q=grades[i*seats+s]['seats'][s];ref=source['seats'][s]
            if q['seat']!=s or ref['seat']!=s:
                raise ValueError('different seat order')
            gain.append(q['value']-ref['value'])
        row=dict(profile=checksum(alt),gain=gain,mean=sum(gain)/seats)
        doc['rows'].append(row)
        print('HYBRID',i,row['mean'],gain,flush=True)
    return doc


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('run',type=Path);p.add_argument('base',type=Path)
    p.add_argument('others',nargs='+',type=Path);p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    with TemporaryDirectory(dir=args.out.parent)as d:
        data=run(args,Path(d))
    with args.out.open('x',encoding='utf8')as f:
        json.dump(data,f,indent=2,allow_nan=False);f.write('\n')
