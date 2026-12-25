"""Display per-hand fixed-price attribution for exchanging later responses without changing RFI."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from actor_response import ARMS,CASES,checksum,effects,load
from compare import CLASSES
from long_report import LABELS


def render(records,cases):
    summaries=[]
    details=[]
    options=[]
    for c in cases:
        doc=load(records/f'actor-response-{c}.json')
        if doc['reference']!=checksum(records/f'mature-grade-{c}.json') or doc['source']!=checksum(records/f'long-bank-{c}.json'):
            raise ValueError('changed comparison')
        samples=doc['samples']
        for first,second in zip(samples[::2],samples[1::2],strict=True):
            seat,g=first['actor'],first['learner']
            if (seat,g)!=(second['actor'],second['learner']) or first['draw']+1!=second['draw']:
                raise ValueError('incorrect pairing')
            key=f'{c}-{g}-{seat}'
            title=f'{LABELS[c]}・{g.upper()}・{("BTN","SB")[seat]}'
            options.append(f'<option value="{key}">{title}</option>')
            rows=[]
            total=sum(x['weight'] for x in first['hands'])
            for x,y in zip(first['hands'],second['hands'],strict=True):
                if any(x[k]!=y[k] for k in ('hand','weight','open')):
                    raise ValueError('changed fixed-hand weights')
                prices={k:(x['prices'][k]+y['prices'][k])/2 for k in ARMS}
                delta=effects(prices)
                contribution=delta['joint']*x['weight']/total
                use=x['open']
                rows.append((abs(contribution),contribution,CLASSES[x['hand']],use,prices,delta,x['joint'],y['joint']))
            rows.sort(reverse=True)
            mass=sum(x[0] for x in rows)
            share=rows[0][0]/mass if mass else 0.
            outside=sum(x[0] for x in rows if not .1<=x[3]<=.9)/mass if mass else 0.
            avg={k:mean([first[k],second[k]]) for k in ('own','others','residual','joint')}
            if abs(sum(x[1] for x in rows)-avg['joint'])>1e-12:
                raise ValueError('per-hand contributions do not sum to price shift')
            print('ACTOR',key,rows[0][2],round(share,5),round(outside,5),'p',round(rows[0][3],8),'joint',rows[0][1],
                  'draws',rows[0][-2:],'base',rows[0][4]['original'],'changed',rows[0][4]['all'])
            cells=''.join(f'<td>{v:+.8f}</td>' for v in avg.values())
            summaries.append(f'<tr><td><a href="study154-{key}.html">{title}</a></td>{cells}<td>{rows[0][2]}・{share:.1%}</td><td>{outside:.1%}</td></tr>')
            table=[]
            for _,contribution,hand,p,v,d,a,b in rows:
                sign='inside' if .1<=p<=.9 else ''
                table.append(f'<tr class="{sign}"><td>{hand}</td><td>{p:.4%}</td><td>{v["original"]:+.6f}</td><td>{v["all"]:+.6f}</td>'
                             f'<td>{d["own"]:+.7f}</td><td>{d["others"]:+.7f}</td><td>{a:+.7f}</td><td>{b:+.7f}</td><td>{contribution:+.7f}</td></tr>')
            details.append(f'<tbody id="{key}"'+(' hidden' if details else '')+'>'+''.join(table)+'</tbody>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>後続の応答によるOpen価格変化</title><style>
body{{font:15px/1.55 system-ui;max-width:1180px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.4rem}}h2{{font-size:1.1rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:10px}}th,td{{padding:6px 4px;text-align:right;border-bottom:1px solid #d9e3e9}}th:first-child,td:first-child{{text-align:left}}th{{background:#eaf2f7}}.inside{{background:#e8f7f1}}</style>
<a href="./">進捗とLarge</a>　<a href="study153.html">補正の内訳</a>　<a href="study152.html">独立の採点先と固定手</a>
<h1>Open価格を動かしたのは本人の応答か、相手の応答か</h1>
<p>初手を固定し、通常241回に対して後続の交換を行う席を変え、毎回全体を採点しました。別学習の240回時点の混合手でOpen−Foldの変化を集計。値はbb、正ならOpen側への移動です。条件名から実レンジを開けます。</p>
<div><table><thead><tr><th>条件・学習・席</th><th>本人だけ</th><th>相手だけ</th><th>相互作用</th><th>全員</th><th>寄与最大の手</th><th>混合帯外の寄与</th></tr></thead><tbody>{''.join(summaries)}</tbody></table></div>
<p>相互作用は全員の変化から本人だけと相手だけの変化を引いた残りです。右2列は手ごとの加重寄与の絶対値の合計に占める割合。混合帯外は採点された本人のOpenが10%未満または90%超の手です。</p>
<h2>固定した手ごとの価格と変化</h2><label>条件 <select id="which">{''.join(options)}</select></label>　緑の行は本人もOpen 10〜90%の手。
<div><table><thead><tr><th>手</th><th>本人Open</th><th>元のEV差</th><th>全員のEV差</th><th>Δ本人だけ</th><th>Δ相手だけ</th><th>Δ全員・組1</th><th>Δ全員・組2</th><th>加重寄与</th></tr></thead>{''.join(details)}</table></div>
<p>EV差と本人・相手の変化は24ボード×2組の平均。加重寄与は全員の平均変化に固定手内の重みを掛けた値で、合計すると上の「全員」に一致します。8人の保存解には変更を加えていません。</p>
<script>const w=document.getElementById('which');w.onchange=()=>{{for(const row of document.querySelectorAll('tbody[id]'))row.hidden=row.id!==w.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(render(a.records,a.cases),encoding='utf-8')
