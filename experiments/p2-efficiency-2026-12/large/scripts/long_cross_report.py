"""Present both learner-level dispersion and combined results without changing fixed hands within a row."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from long_cross import CASES,FIELDS,contrast,checksum,load
from long_report import LABELS


TESTS={'horizon':('通常240回 − 通常80回',('240','all'),('80','all')),
       'long':('240回＋補正 − 通常241回',('240','full'),('240','following')),
       'short':('80回＋補正 − 通常81回',('80','full'),('80','following')),
       'now':('240回＋補正 − 通常240回',('240','full'),('240','all'))}


def render(records,cases):
    groups=[]
    links=[]
    for c in cases:
        record=load(records/f'long-cross-{c}.json')
        if record['bank']!=checksum(records/f'long-bank-{c}.json'):
            raise ValueError('wrong holdout')
        groups.append((LABELS[c],record['matrix']))
        for seat,counts in record['counts'].items():
            position={'0':'BTN','1':'SB'}[seat]
            links.append(f'<tr><td><a href="study152-{c}.html">{LABELS[c]}・{position}</a></td>'+''.join(f'<td>{v}</td>' for v in counts)+
                         f'<td><a href="study151-{c}-a.html">学習A</a>　<a href="study151-{c}-b.html">学習B</a></td></tr>')
    panels=[]
    for k,(_,x,y) in TESTS.items():
        for group in ('mean','a','b'):
            lines=[]
            idx=slice(None) if group=='mean' else slice(0,2) if group=='a' else slice(2,4)
            for name,matrix in groups:
                for age,selection in matrix.items():
                    for h,v in selection.items():
                        new,old=v[x[0]][x[1]],v[y[0]][y[1]]
                        vals=contrast(new,old)
                        delta=[mean(vals[f][idx]) for f in FIELDS]
                        start,end=[mean(r['absolute'] for r in rows[idx]) for rows in (old,new)]
                        cells=''.join(f'<td class="{"good" if d<0 else "bad" if d>0 else ""}">{d:+.6f}</td>' for d in delta[:4])
                        lines.append(f'<tr><td>{name}</td><td>{age}</td><td>{h}</td><td>{start:.5f} → {end:.5f}</td>{cells}<td>{delta[4]:+.6f}</td></tr>')
                        if age==h=='240' and k in ('horizon','long'):
                            print('MATURE',name,k,group,round(start,6),round(end,6),*[round(d,7) for d in delta])
            panels.append(f'<tbody id="{k}-{group}"'+('' if k=='horizon' and group=='mean' else ' hidden')+'>'+''.join(lines)+'</tbody>')
    options=''.join(f'<option value="{k}">{v[0]}</option>' for k,v in TESTS.items())
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>固定手とPostflopの学習量</title><style>
body{{font:15px/1.6 system-ui;max-width:1160px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.4rem}}h2{{font-size:1.1rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:10px}}th,td{{padding:6px 4px;text-align:right;border-bottom:1px solid #d9e3e9}}th:first-child,td:first-child{{text-align:left}}th{{background:#eaf2f7}}tbody[id] tr:nth-child(4n){{background:#edf6f6}}.good{{color:#00634c}}.bad{{color:#a33b19}}</style>
<a href="./">進捗とLarge</a>　<a href="study151.html">80回の採点先での検証</a>
<h1>Postflopの学習量と混合手を別々に変えて採点</h1>
<p>別の学習で、同じ初期条件から80回と240回の戦略を作りました。「継続先」は採点に使うHU戦略の学習回数。「固定手」はOpen頻度10〜90%の手と重みを選ぶ学習回数です。各行内では同じ手・同じ継続先・同じ24ボード×2組を使います。</p>
<label>比較 <select id="test">{options}</select></label>　<label>学習 <select id="group"><option value="mean">2学習平均</option><option value="a">A</option><option value="b">B</option></select></label>
<div><table><thead><tr><th>3人・条件</th><th>継続先</th><th>固定手</th><th>絶対差：比較元 → 候補</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ絶対差</th><th>Δ偏り</th><th>ΔOpen−Fold</th></tr></thead>{''.join(panels)}</table></div>
<p>単位bb、緑は減少。青地は継続先と固定手をともに240回にした行です。逸脱はPF NashConv。固定手だけを入れ替えても、全手で計算する逸脱とHeldは変わりません。偏りは席内で平均したOpen−Foldの絶対値を集計しています。</p>
<h2>混合手の入れ替わりと実レンジ</h2><div><table><thead><tr><th>独立の学習・席</th><th>80回</th><th>240回</th><th>共通クラス</th><th>採点したPFの比較</th></tr></thead><tbody>{''.join(links)}</tbody></table></div>
<p>両時点の3人表は同一です。クラス数が少ない場合は個別の手に結果が左右されます。240回の解も正解とは限らず、学習を延ばしたときの判定の変化を調べたものです。8人の保存解は変更していません。</p>
<script>const t=document.getElementById('test'),g=document.getElementById('group');t.onchange=g.onchange=()=>{{for(const row of document.querySelectorAll('tbody[id]'))row.hidden=row.id!==t.value+'-'+g.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(render(a.records,a.cases),encoding='utf-8')
