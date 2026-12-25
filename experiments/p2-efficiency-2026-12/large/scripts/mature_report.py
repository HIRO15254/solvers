"""Factorial decomposition at 241 iterations with the same long-run external continuations."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from long_report import LABELS
from mature_parts import CASES,FIELDS,checksum,contrast,load


TITLES={'balance':'後続の交換','allocate':'配分','full':'併用','interaction':'併用 − 各効果の和'}


def factors(records,c):
    fp=records/f'long-cross-{c}.json'
    grade=load(records/f'mature-grade-{c}.json')
    if grade['source']!=checksum(fp) or grade['exports']!=checksum(records/f'mature-parts-{c}.json'):
        raise ValueError('different holdout')
    ref=load(fp)['matrix']['240']['240']['240']
    panel={**grade['panel'],'full':ref['full']}
    for v in panel.values():
        for i,x in enumerate(v):
            if any({s:p[k] for s,p in x['seat'].items()}!={s:p[k] for s,p in ref['following'][i]['seat'].items()}
                   for k in ('weight','classes')):
                raise ValueError('cohort changed')
    delta={k:contrast(v,ref['following']) for k,v in panel.items()}
    delta['interaction']={f:[v-a-b for v,a,b in zip(delta['full'][f],delta['allocate'][f],delta['balance'][f],strict=True)] for f in FIELDS}
    return delta


def render(records,cases):
    parts={c:factors(records,c) for c in cases}
    body=[]
    for k,idx in [('mean',slice(4)),('a',slice(2)),('b',slice(2,4))]:
        out=[]
        for c,d in parts.items():
            for op,label in TITLES.items():
                cells=[]
                result=[]
                for f in FIELDS:
                    v=mean(d[op][f][idx])
                    result.append(round(v,8))
                    color='' if op=='interaction' or f=='signed' else ('lower' if v<0 else 'higher' if v>0 else '')
                    cells.append(f'<td class="{color}">{v:+.7f}</td>')
                print('EFFECT',c,k,op,*result)
                out.append(f'<tr><td>{LABELS[c]}</td><td>{label}</td>'+''.join(cells)+'</tr>')
        body.append(f'<tbody id="{k}"'+('' if k=='mean' else ' hidden')+'>'+''.join(out)+'</tbody>')
    links='　'.join(f'<a href="study153-{c}-{g}.html">{LABELS[c]}・学習{g.upper()}</a>' for c in cases for g in 'ab')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>後続の交換と配分の効果</title><style>
body{{font:15px/1.6 system-ui;max-width:1120px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.4rem}}h2{{font-size:1.14rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:10px}}th,td{{padding:7px 5px;text-align:right;border-bottom:1px solid #d9e3e9}}th:nth-child(-n+2),td:nth-child(-n+2){{text-align:left}}th{{background:#eaf2f7}}tr:nth-child(4n){{background:#f2f4f7;color:#546470}}.lower{{color:#00634c}}.higher{{color:#a33b19}}</style>
<a href="./">進捗とLarge</a>　<a href="study152.html">採点側の学習量の検証</a>
<h1>どちらの操作でOpen側に偏るのか</h1>
<p>「後続の交換」は各席の初手を変えず、手番が戻ったときだけ現在の選択に近づけます。「配分」は初手を含め、行動ごとの総量を保ちながらハンドの構成を変えます。「併用」は交換の後に配分します。</p>
<label>表示 <select id="group"><option value="mean">2学習平均</option><option value="a">学習A</option><option value="b">学習B</option></select></label>　候補 − 通常241回。単位bb。
<div><table><thead><tr><th>3人・条件</th><th>操作</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ絶対差</th><th>Δ偏り</th><th>ΔOpen−Fold</th></tr></thead>{''.join(body)}</table></div>
<p>別学習の240回で混合手と継続先を固定。各学習を24ボード×2組で比較しました。緑は減少。逸脱はPF NashConv。偏りは席ごとのOpen−Fold平均の絶対値です。最後の列が正ならOpen有利の側への移動で、必ずしも悪化ではありません。</p>
<p>灰色は併用の効果から各操作単独の効果を引いた残り。固定手の選択や継続先を途中で変えずに計算しています。8人には適用していません。</p>
<h2>通常・交換・配分・併用のレンジ</h2>{links}
<script>const b=document.getElementById('group');b.onchange=()=>{{for(const r of document.querySelectorAll('tbody'))r.hidden=r.id!==b.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(render(a.records,a.cases),encoding='utf-8')
