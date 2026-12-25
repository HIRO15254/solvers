"""Transfer first-table seeding and gradual PF initialization to other cash games."""
from argparse import ArgumentParser
import json
from pathlib import Path
import tomllib

from first_table import trial
from screen import FIXTURES,checksum,input_text


def fixture(game,t):
    if game=='g4deep':
        from reference import control
        original=fixture('g4c',t)
        head=control(t,32).split('[tree]')[0].replace('players = 2','players = 4')
        text=head+'[tree]'+original.split('[tree]')[1]
        doc=tomllib.loads(text)
        if (doc['table']['players']!=4 or doc['table']['stack']!=150 or
                any(doc[k]!=tomllib.loads(original)[k] for k in ('tree','solver','run'))):
            raise ValueError('changed four-seat menu or solver')
        return text
    original=tomllib.loads((FIXTURES/f'{game}.toml').read_text(encoding='utf8'))
    if game=='g3':
        text=(input_text(game,t).replace('refresh_every = 2','refresh_every = 32')
              .replace('refresh_until = 2','refresh_until = 96'))
    else:
        text=(input_text(game,t).replace('first_pass_iterations = 2','leaf_groups = "none"')
              .replace('max_iterations = 2',f'max_iterations = {t}').replace('check_every = 1000','check_every = 32')
              .replace('three_way = "checkdown"','three_way = "solve"\n\n[solver.values.solve]\n'
                       'training_deals = 20000\nvalue_deals = 100\nrefresh_every = 32\nrefresh_until = 96'))
    actual=tomllib.loads(text)
    if (any(actual[k]!=original[k]for k in ('table','tree')) or actual['solver']['stop']['max_iterations']!=t
            or actual['solver']['leaves']['leaf_groups']!='none' or actual['solver']['values']['solve']['refresh_until']!=96):
        raise ValueError('mismatched game or schedule')
    return text


def initial_arms(game):
    start = 'seed3+shallow' if game == 'g4deep' else 'seed3'
    return [start, start + '+launch=8']


def run(args):
    args.dest.mkdir(parents=True,exist_ok=False)
    doc=dict(binary=checksum(args.binary),threads=args.threads,game=args.game,cases=[])
    for seed in args.seeds:
        paired={}
        arms=initial_arms(args.game)
        for arm in ['base',*(arms if seed%2==0 else arms[::-1])]:
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between arms')
            rec=trial(args,seed,arm,source=lambda t:fixture(args.game,t))
            paired[arm]=rec
            base=paired['base']
            if any(rec[k]!=base[k] for k in ('config','prefix','eval_seed')):
                raise ValueError('incompatible first pass')
            if arm!='base':
                for p,q in zip(base['points'],rec['points'],strict=True):
                    if p['table']!=q['common_table'] or p['t']!=q['t']:
                        raise ValueError('unmatched reprice')
            if len(paired)==3:
                initial=[r['points'][0]['table']for r in paired.values()]
                if initial[0]==initial[1] or initial[1]!=initial[2]:
                    raise ValueError('initial table was not isolated')
            endpoint=rec['points'][-1];cutoff=base['points'][-1]['seconds']
            match=next((q for q in reversed(rec['points'])if q['seconds']<=cutoff),None)
            rec['at_time']=match['t'] if match else None
            doc['cases'].append(rec)
            tmp=args.dest/'transfer.part';tmp.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf8')
            tmp.replace(args.dest/'transfer.json')
            print('LAUNCH_TRANSFER',args.game,seed,arm,rec['at_time'],round(endpoint['native']['conv'],6),
                  round(endpoint.get('common',endpoint['native'])['conv'],6),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('dest',type=Path);p.add_argument('game',choices=['g3','g4c','g4deep'])
    p.add_argument('--threads',type=int,default=2);p.add_argument('--seeds',type=int,nargs='+',default=[146,147])
    args=p.parse_args();args.confirm=False;run(args)
