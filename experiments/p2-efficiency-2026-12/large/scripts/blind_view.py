"""Open the campaign range viewer at the SB decision without cropping earlier actions."""
import argparse
import json
from pathlib import Path

from blind_run import variants
from handoff_run import CLOCKS
from view import compact, render_page, viewer


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('n', type=int, choices=CLOCKS)
    p.add_argument('page', type=Path)
    p.add_argument('--split',action='store_true')
    args=p.parse_args()
    n=args.n
    steps, seconds=CLOCKS[n]
    start=['fold']*(n-2)
    profiles=[]
    for policy,when in [('all',f'{steps}回'),('clock',f'{seconds}秒')]:
        for g in 'ab':
            for arm in variants(args.split):
                label={'ref':'対照','blind':'SB以降のみ割引','sb':'SBだけ割引','bb':'BBだけ割引'}[arm]
                name=f'{g.upper()}・{when}・{label}'
                nodes=compact(args.root/f'{g}{n}-{arm}'/f'pf-{policy}.json')
                if nodes[tuple(start)]['actor']!=1 or nodes[tuple(start)]['actions']!=['check','raise-to:3']:
                    raise ValueError('unexpected SB decision')
                profiles.append((name,nodes))
    names=[name for name,_ in profiles]
    data=dict(labels=names,ref=None,bb=1,nodes=viewer.build(profiles,['BTN','SB','BB','CO'][:n],{},{},{}))
    script='cur=find('+json.dumps(start)+');dx="p:"+L[1];dy="p:"+L[0];render();'
    render_page(args.page,data,extra_script=script)


if __name__=='__main__':
    main()
