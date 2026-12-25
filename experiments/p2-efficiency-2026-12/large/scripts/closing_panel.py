"""Check closing_exchange against other PF continuations, including BB's invariant BR."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from closing_exchange import candidates
from extend_pair import measure
from panel import grade, gap
from screen import checksum


def play(args):
    observed = json.loads(args.own.read_bytes())
    saved = json.loads(args.baseline.read_bytes())
    if (observed['baseline'] != checksum(args.baseline) or saved['scorer'] != checksum(args.binary)
            or 'PANEL_TRAINING_SEEDS' in os.environ):
        raise ValueError('different reference or scorer')
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    out = dict(own=checksum(args.own), scorer=saved['scorer'], banks=[])
    with TemporaryDirectory(dir=args.out.parent) as folder:
        paths = []
        for folder_id,(data,source) in enumerate(zip(observed['pairs'],args.origins,strict=True)):
            if data['reader'] != checksum(args.reader):
                raise ValueError('reader changed')
            for case in data['cases']:
                home = source/case['arm']
                profile = home/'512.json'
                dst = Path(folder)/f"{folder_id}-{case['arm']}"
                dst.mkdir()
                built = candidates(args.reader,home/'run',profile,3,dst)
                if any(case[k] != built[k] for k in ('profile','header','variants')):
                    raise ValueError('candidates changed')
                paths.extend([profile,dst/'cards.json',dst/'free.json'])
        if len(paths) != 12:
            raise ValueError('incomplete training sample')
        for bank,folder in zip(saved['independent'],args.banks,strict=True):
            state = folder/'run/checkpoint.mwckpt'
            if checksum(state) != bank['checkpoint']:
                raise ValueError('continuation bank changed')
            grades = grade(args.binary,state,[folder/'2-512.json',*paths],
                           ['--seed',str(bank['seed']),'--eval-boards',str(bank['boards'])])
            if gap(*grades[:2]) != 0 or measure(grades[0]) != bank['control']:
                raise ValueError('independent replay failed')
            records = []
            for j in range(2,len(grades),3):
                row = []
                for e in grades[j:j+3]:
                    if [s['seat'] for s in e['seats']] != [0,1,2]:
                        raise ValueError('seat order changed')
                    bb = e['seats'][2]
                    row.append(dict(**measure(e),by_seat=[s['gain'] for s in e['seats']],bb_value=bb['value']))
                best = [r['by_seat'][2]+r['bb_value'] for r in row]
                if max(best)-min(best)>1e-9:
                    raise ValueError('changing only BB altered BB best-response payoff')
                records.append(row)
            out['banks'].append(dict(checkpoint=bank['checkpoint'],boards=bank['boards'],
                                     seed=bank['seed'],records=records))
            print('CLOSING_BANK',bank['seed'],[[round(x['conv'],7) for x in row] for row in records],flush=True)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(out,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for k in ('binary','reader','baseline','own'):
        parser.add_argument(k,type=Path)
    for k in ('origins','banks'):
        parser.add_argument('--'+k,nargs=2,type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    play(parser.parse_args())
