"""Show the sign and magnitude of paired changes in two independent pricing environments."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from split_rebank import FIELDS,SEEDS,checksum,load


def build(records):
    panels={'both':[],'one':[],'two':[]}
    counts=[[0,0,0] for _ in FIELDS[:4]]
    for c,label in [('N3','3人60bb'),('N4','4人120bb Ante')]:
        f=records/f'split-native-grade-{c}.json'
        prev=records/f'ahead-flow-{c}.json'
        old=load(f)
        baseline=load(prev)
        new=load(records/f'split-rebank-{c}.json')
        if (new['source']!=checksum(f) or old['ref']!=checksum(prev) or new['cohort']!=baseline['cohort'] or
                (new['seed'],new['bank']['eval_seed'])!=SEEDS[c]):
            raise ValueError('experiment mismatch')
        for i,g in enumerate('ab'):
            learner=baseline['training'][i]['seed']
            link=f'<a href="study163-{c}-{g}.html">{label}・{learner}</a>'
            results=[]
            for name,draw,p,q in [('元',old['prices']['eval_seed'],old['rows'],baseline['paired']['following']),
                                  ('別',new['bank']['eval_seed'],new['paired']['first'],new['paired']['control'])]:
                by_draw=[[x[k]-y[k] for k in FIELDS] for x,y in zip(p,q,strict=True) if x['learner']==i]
                if len(by_draw)!=2:
                    raise ValueError('missing sample pair')
                values=[mean(v) for v in zip(*by_draw,strict=True)]
                print('RECHECK_COMPARE',c,learner,name,*[round(x,7) for x in values])
                results.append(by_draw)
                for mode,d in zip(panels,[values,*by_draw],strict=True):
                    group=f'{draw} / {draw+1}' if mode=='both' else str(draw+(mode=='two'))
                    cells=''.join(f'<td class="{"" if x==0 or j==4 else "good" if x<0 else "bad"}">{x:+.7f}</td>' for j,x in enumerate(d))
                    panels[mode].append(f'<tr><td>{link}</td><td>{name}・{group}</td>{cells}</tr>')
            for j,cnt in enumerate(counts):
                means=[mean(row[j] for row in pair) for pair in results]
                cnt[0]+=means[0]<0
                cnt[1]+=means[1]<0
                cnt[2]+=all(row[j]<0 for pair in results for row in pair)
    print('OLD_NEW_EVERY_DRAW',counts)
    tables=''.join(f'<tbody id="{key}"'+('' if key=='both' else ' hidden')+'>'+''.join(rows)+'</tbody>' for key,rows in panels.items())
    summary=''.join(f'<tr><td>{name}</td>'+''.join(f'<td>{x}/4</td>' for x in values)+'</tr>' for name,values in zip(('逸脱','Held','絶対差','偏り'),counts,strict=True))
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>二期間の補正と独立した継続先</title><style>
body{{font:15px/1.5 system-ui;max-width:1160px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}h2{{font-size:1.1rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{margin:10px 0;width:100%;font-size:14px;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:6px;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf2f6}}.good{{color:#006345}}.bad{{color:#9a3719}}tbody[id] tr:nth-child(odd){{background:#f4f8fa}}</style>
<a href="./">進捗とLarge</a>　<a href="study163.html">通常・追加1反復と時間</a>
<h1>同じ補正を別の継続先・新ボードで再採点</h1>
<p>初手の総量を保った二期間平均から、実際に1回余分に学習した通常平均を引いた差です。混合手は同じ集合と重みで固定。変更したのはHU戦略・3人表などの継続先と採点ボードです。</p>
<label>ボード <select id="draw"><option value="both">2組平均</option><option value="one">1組目</option><option value="two">2組目</option></select></label>
<div><table><thead><tr><th>レンジ・学習seed</th><th>採点先・ボードseed</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>Open−Fold</th></tr></thead>{tables}</table></div>
<h2>改善した学習数</h2><div><table><thead><tr><th>指標</th><th>元の2組平均</th><th>別の2組平均</th><th>全4組で減少</th></tr></thead><tbody>{summary}</tbody></table></div>
<p>単位bb、緑が減少。3人は各24ボード、4人は各48ボード。各木2学習で、同じ戦略を別の継続先で評価しても学習数は増やしません。学習seedから同じレンジを開けます。</p>
<script>const m=document.getElementById('draw');m.onchange=()=>{{for(const b of document.querySelectorAll('tbody[id]'))b.hidden=b.id!==m.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(build(a.records),encoding='utf-8')
