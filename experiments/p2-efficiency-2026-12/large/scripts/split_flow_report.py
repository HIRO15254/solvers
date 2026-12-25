"""Display both fixed hand selectors without counting them as extra training runs."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from split_flow import NEW,checksum,load


NAMES={'all':'通常平均','root':'平方根平均','first':'初手の総量維持','flow':'全手番の総量維持'}


def build(records):
    blocks=[]
    for c,title in [('A','4人150bb Ante・128回'),('B','3人100bb・256回')]:
        data=load(records/f'split-flow-{c}.json')
        ref=records/('split-holdout-A.json' if c=='A' else 'split-transfer-B.json')
        if data['source']!=checksum(ref):
            raise ValueError('source changed')
        panel=data['paired']
        blocks.append(f'<h2>{title}</h2><div><table><thead><tr><th>学習</th><th>戦略</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>符号</th><th>総量ずれ</th><th>補正ms</th></tr></thead>')
        for selected in ('both','left','right'):
            for base in ('all','root','raw'):
                rows=[]
                for i,t in enumerate(data['training']):
                    def values(k):
                        sample=[r for r in panel[k] if r['learner']==i]
                        if len(sample)!=2:
                            raise ValueError('expected two draws per learner')
                        observations=[v for r in sample for j,v in enumerate((r,r['other'])) if selected=='both' or (selected=='left')==(i==j)]
                        return [mean(r[f] for r in sample) for f in ('conv','held')]+[mean(r[f] for r in observations) for f in ('absolute','bias','signed')]
                    prior=values(base) if base!='raw' else [0.]*5
                    for k,name in NAMES.items():
                        y=[x-w for x,w in zip(values(k),prior,strict=True)]
                        if k in NEW and base=='all':
                            print('PROJECTED',c,t['seed'],selected,k,*[round(v,7) for v in y])
                        cells=''.join(f'<td class="{"" if base=="raw" or v==0 or j==4 else "down" if v<0 else "up"}">{v:+.6f}</td>' for j,v in enumerate(y))
                        spread=t[k]['overall'] if k in NEW else t['flow']['unconstrained'] if k=='root' else 0.
                        millis=f'{1000*t[k]["seconds"]:.1f}' if k in NEW else '—'
                        link=f'<a href="study160-{c}-{"ab"[i]}.html">{t["seed"]}</a>'
                        rows.append(f'<tr><td>{link}</td><td>{name}</td>{cells}<td>{spread:.3g}</td><td>{millis}</td></tr>')
                blocks.append(f'<tbody data-key="{selected}-{base}"'+('' if selected=='both' and base=='all' else ' hidden')+'>'+''.join(rows)+'</tbody>')
        blocks.append('</table></div>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>行動総量を合わせた二期間平均</title><style>
body{{font:15px/1.5 system-ui;max-width:1220px;margin:15px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}h2{{font-size:1.08rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{width:100%;font-size:14px;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:5px;text-align:right}}td:nth-child(2),th:nth-child(2){{text-align:left}}th{{background:#ebf2f6}}tbody tr:nth-child(5){{border-top:2px solid #89a8b7}}.up{{color:#9a3719}}.down{{color:#006345}}</style>
<a href="./">進捗とLarge</a>　<a href="study159.html">4人の対照</a>　<a href="study158.html">3人の対照</a>
<h1>二期間の平方根平均で行動総量を維持する</h1>
<p>初手だけ、または全手番で、各行動の合計コンボ数を通常平均と同じに補正。相手の到達は掛けず、本人がそこまでの行動を取る確率を掛けます。学習番号から比較レンジへ移動できます。</p>
<label>成績 <select id="base"><option value="all">通常平均との差</option><option value="root">平方根平均との差</option><option value="raw">実測値</option></select></label>　<label>固定手 <select id="hands"><option value="both">両組平均</option><option value="left">4人859 / 3人1103</option><option value="right">4人863 / 3人1113</option></select></label>
{''.join(blocks)}
<p>単位bb、緑は減少。符号はOpen−Fold、偏りは席ごとの符号平均の絶対値を重み付け平均。4人は独立の144回継続先で新しい32枚×2組、3人は前回と同じ独立継続先で24枚×2組を使用。3人の固定手は通常の2学習から選び、4人は別の2学習から選択。</p>
<p>総量ずれは全手番での最大絶対差（コンボ）。補正msは平方根平均を作った後の計算のみで、保存や読込は含みません。</p>
<script>const b=document.getElementById('base'),h=document.getElementById('hands');b.onchange=h.onchange=()=>{{for(const x of document.querySelectorAll('tbody'))x.hidden=x.dataset.key!==h.value+'-'+b.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(build(a.records),encoding='utf-8')
