"""A full-table byte comparison, not a prediction of resident memory for retained rows."""
from argparse import ArgumentParser
from pathlib import Path
from held_train import load,checksum,write


def record(study,records):
    root=study/'shelter/part1000-run'
    plan=load(study/'study189/large-resources.json')
    saved=load(root/'run.json')
    source=checksum(root/'run.toml')
    if (source!=load(records/'size-sample.json')['source']['run.toml'] or plan['configHash']!=saved['configHash'] or
            plan['status']!='valid' or plan['gameKind']!='mw-preflop' or plan['table']['players']!=8):
        raise ValueError('not the Large reference')
    usage=plan['resources']
    if (usage['strategyBytes']!=16*usage['slots'] or usage['memoryEstimateBytes']!=sum(usage[k] for k in
            ('strategyBytes','tableBytes','workspaceBytes','treeBytes'))):
        raise ValueError('resource units changed')
    return dict(source=source,config=plan['configHash'],resources=usage,one_f64_per_slot=8*usage['slots'])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('collect','check'))
    a=p.parse_args()
    t=record(a.study,a.records)
    file=a.records/'view-capacity.json'
    if a.stage=='collect':
        write(file,t)
    elif t!=load(file):
        raise ValueError('resource receipt changed')
    print(t['config'],t['resources']['slots'],round(t['one_f64_per_slot']/2**30,3),'GiB for one f64 per slot')
