"""Keep the realization mass of a later response fixed while changing the opening range."""
from argparse import ArgumentParser
import json
from pathlib import Path

from bank_replay import replay
from open_extract import extract
from transfer_game import GAMES
from transfer_scores import report


def run(binary,cache,src,out,code):
    game=GAMES[code]
    root=src/code
    old=json.loads((root/'result.json').read_bytes())
    dest=out/code
    dest.mkdir(parents=True)
    paths=[]
    records={}
    modes=('all','continue','reply')
    for i,g in enumerate('ab'):
        d=root/g
        paths.append(d/'pf-all.json')
        for mode in modes[1:]:
            path=dest/f'{g}-{mode}.json'
            r=extract(d,path,game.seats,mode,opening=f'raise-to:{game.opening}',small_blind_open=game.bb>1)
            if any(r[k]!=old['training'][i]['mass'][k] for k in ('before','signals')):
                raise ValueError('wrong training data')
            paths.append(path)
            records[f'{g}-{mode}']=r
    bank=replay(binary,cache,root/'bank',dest/'prices',paths,seed=old['bank']['eval_seed'])
    data=report(root,game,bank,modes=modes,prices_dir=dest/'prices')
    if json.loads(json.dumps(data['paired']['all']))!=old['paired']['all']:
        raise ValueError('replayed baseline mismatch')
    bank.pop('scores')
    data.update(code=code,training=records,bank=bank)
    (dest/'result.json').write_text(json.dumps(data,indent=1,allow_nan=False)+'\n',encoding='utf-8')
    print('REPLAY',code,[(k,round(v['conv'],6),round(v['absolute'],6),round(v['bias'],6)) for k,v in data['summary'].items()],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','src','out'):
        p.add_argument(key,type=Path)
    p.add_argument('games',nargs='+',choices=GAMES)
    args=p.parse_args()
    for code in args.games:
        run(args.binary,args.cache,args.src,args.out,code)
