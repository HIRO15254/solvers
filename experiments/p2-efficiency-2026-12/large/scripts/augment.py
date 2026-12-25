"""Add one variant without overwriting the original measurements or their tables."""
from argparse import ArgumentParser
import json
from pathlib import Path
from first_table import trial
from screen import checksum


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path)
    parser.add_argument('dest',type=Path,help='existing residual/cross run containing the matching base')
    parser.add_argument('arm')
    parser.add_argument('seeds',nargs='+',type=int)
    parser.add_argument('--threads',default=2,type=int)
    parser.add_argument('--extend',action='store_true',help='add only new seeds to a matching completed arm')
    parser.add_argument('--transfer',action='store_true',help='reuse a matched short-stack launch_transfer study')
    parser.add_argument('--endpoint-only',action='store_true',
                        help='requires endpoint-only.patch; save intermediate PFs without scoring them')
    args=parser.parse_args()
    data=json.loads((args.dest/('transfer.json' if args.transfer else 'first-table.json')).read_bytes())
    options={}
    if args.transfer:
        from launch_transfer import fixture, initial_arms
        if data['game'] not in ('g3','g4c','g4deep'):
            raise ValueError('unknown transfer fixture')
        options['source']=lambda t:fixture(data['game'],t)
    output=args.dest/f'added-{args.arm}.json'
    if output.exists()!=args.extend or args.arm=='base' or data['threads']!=args.threads:
        raise ValueError('check --extend, arm name and original thread count')
    identity=dict(binary=checksum(args.binary),reference_binary=data['binary'],threads=args.threads)
    if args.endpoint_only:
        identity['endpoint_only']=True
    report=dict(identity,cases=[])
    if args.extend:
        report=json.loads(output.read_bytes())
        if report.get('endpoint_only',False)!=args.endpoint_only or any(report[k]!=v for k,v in identity.items()):
            raise ValueError('changed binary or thread count')
        cases=report['cases']
        for ref,row in zip(cases[::2],cases[1::2],strict=True):
            if ref['arm']!='base' or ref not in data['cases'] or row['seed']!=ref['seed'] or row['arm']!=args.arm:
                raise ValueError('incompatible prior pair')
            for old in (ref,row):
                folder=args.dest/f"{old['seed']}-{old['arm']}"
                if any(checksum(folder/f"{p['t']}.json")!=p['profile'] for p in old['points']):
                    raise ValueError('changed prior profile')
    if len(set(args.seeds))!=len(args.seeds) or any((args.dest/f'{s}-{args.arm}').exists() for s in args.seeds):
        raise ValueError('duplicate seed or existing run directory')
    for seed in args.seeds:
        if (args.dest/'STOP').exists():
            raise SystemExit('stopped before next pair')
        ref,=[r for r in data['cases'] if r['seed']==seed and r['arm']=='base']
        args.confirm=ref['points'][-1]['t']==256
        for p in ref['points']:
            if checksum(args.dest/f'{seed}-base'/f"{p['t']}.json")!=p['profile']:
                raise ValueError('changed reference profile')
        row=trial(args,seed,args.arm,endpoint_only=args.endpoint_only,**options)
        if any(row[k]!=ref[k]for k in ('prefix','config','eval_seed')):
            raise ValueError('input, first pass or evaluation seed changed')
        for item,other in zip(row['points'],ref['points'],strict=True):
            if item['t']!=other['t'] or item['common_table']!=other['table']:
                raise ValueError('reference table or timestamp mismatch')
        if row['points'][0]['table']==ref['points'][0]['table']:
            raise ValueError('three-way variant not applied')
        if args.transfer:
            warm,=[r for r in data['cases'] if r['seed']==seed and r['arm']==initial_arms(data['game'])[1]]
            if row['points'][0]['table']!=warm['points'][0]['table']:
                raise ValueError('changed initial three-player table')
        report['cases'].extend([ref,row])
        tmp=output.with_suffix('.part')
        tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        tmp.replace(output)
        print('ADDED',seed,args.arm,[(p['t'],round(p['native']['conv'],6),round(p['common']['conv'],6))
                                     for p in row['points'] if p['native'] is not None],flush=True)


if __name__=='__main__':
    main()
