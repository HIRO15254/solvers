"""Render fresh continuation and original continuation panels using the same two external cohorts."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from split_holdout import FIELDS,checksum,load


def build(records):
    data=load(records/'split-holdout-A.json')
    if (data['reference']!=checksum(records/'split-transfer-A.json') or
            data['baseline']!=checksum(records/'balance-deep-A.json')):
        raise ValueError('wrong source')
    parts=[]
    for depth in ('144','48'):
        p=data['panels'][depth]
        seed='154・32枚×2組' if depth=='144' else '211・48枚×2組'
        for mode in ('delta','all','root'):
            rows=[]
            for i in range(2):
                for j in range(2):
                    def metrics(k):
                        pairs=[r for r in p[k] if r['learner']==i]
                        if len(pairs)!=2:
                            raise ValueError('missing draw')
                        obs=[r if i==j else r['other'] for r in pairs]
                        values=[mean(r[f] for r in (pairs if f in ('conv','held') else obs)) for f in FIELDS]
                        counts=[len(obs[0]['seat'][actor]['classes']) for actor in ('3','0')]
                        return values,counts
                    old,sizes=metrics('all')
                    new,other=metrics('root')
                    if sizes!=other:
                        raise ValueError('changed hands')
                    delta=[x-y for x,y in zip(new,old,strict=True)]
                    vals={'all':old,'root':new,'delta':delta}[mode]
                    cells=''.join(f'<td class="{"" if mode!="delta" or v==0 or ix==4 else "up" if v>0 else "down"}">{v:+.6f}</td>' for ix,v in enumerate(vals))
                    link=f'study158-A-{"ab"[i]}.html'
                    rows.append(f'<tr><td><a href="{link}">{data["seeds"][i]}</a></td><td>{data["seeds"][4+j]}</td><td>{sizes[0]} / {sizes[1]}</td>{cells}</tr>')
            if mode=='delta':
                parts.append(f'<h2>継続先 {depth}回　<small>seed {seed}</small></h2><div><table><thead><tr><th>学習</th><th>手の選定</th><th>CO / BTNの手数</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>符号</th></tr></thead>')
            parts.append(f'<tbody data-mode="{mode}"'+('' if mode=='delta' else ' hidden')+'>'+''.join(rows)+'</tbody>')
        parts.append('</table></div>')
        print('EXTERNAL_DELTA',depth,*[round(mean(r[k] for r in p['root'])-mean(r[k] for r in p['all']),7) for k in ('conv','held')])
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>4人の独立評価</title><style>
body{{font:15px/1.5 system-ui;max-width:1100px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}h2{{font-size:1.08rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:6px;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf2f6}}.up{{color:#9a3719}}.down{{color:#006345}}</style>
<a href="./">進捗とLarge</a>　<a href="study158.html">元の手選びと比較</a>
<h1>4人150bb Ante：継続先も混合手も別学習で決める</h1>
<p>学習153・181の128回平均と、56回までとその後に分けた平方根平均を比較。手は別の128回学習859・863で固定し、継続先とボードを入れ替えます。各学習の番号から同じ4戦略のレンジを確認できます。</p>
<label>表示 <select id="mode"><option value="delta">平方根平均 − 通常平均</option><option value="all">通常平均</option><option value="root">平方根平均</option></select></label>
{''.join(parts)}
<p>単位bb、緑は減少。各表は2学習で、固定手の選び方によって同じ学習を2行ずつ表示します。逸脱とHeldは手の選定に依存しないため重複します。偏りは席ごとに符号の平均の絶対値を取ってから手の重みで平均、符号はOpen−Foldです。</p>
<p>144回は新しい採点ボード、48回は以前の保存価格を用いて同じ手で集計した対照です。ボード数・乱数・HUと3人表が同時に変わるため、反復数だけの効果ではありません。</p>
<script>const m=document.getElementById('mode');m.onchange=()=>{{for(const b of document.querySelectorAll('tbody'))b.hidden=b.dataset.mode!==m.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(build(a.records),encoding='utf-8')
