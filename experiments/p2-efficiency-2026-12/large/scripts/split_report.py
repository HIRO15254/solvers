"""Single-trajectory endpoint contrasts on the mature two-tree price bank."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from long_report import LABELS
from mature_parts import CASES,FIELDS,checksum,contrast,load


TESTS={'root':('平方根平均','通常241回'),'suffix':('後半のみ','通常241回'),'versus':('平方根平均','後半のみ')}


def render(records,cases):
    panels={k:[] for k in TESTS}
    times=[]
    for c in cases:
        src=records/f'long-cross-{c}.json'
        meta=records/f'split-parts-{c}.json'
        result=load(records/f'split-grade-{c}.json')
        if result['source']!=checksum(src) or result['exports']!=checksum(meta):
            raise ValueError('inconsistent reference')
        original=load(src)['matrix']['240']['240']['240']['following']
        p=result['panel']
        for scores in p.values():
            for row,prior in zip(scores,original,strict=True):
                if any({s:v[k] for s,v in row['seat'].items()}!={s:v[k] for s,v in prior['seat'].items()} for k in ('classes','weight')):
                    raise ValueError('different fixed hands')
        for i,t in enumerate(load(meta)):
            g=t['learner']
            if (t['source']!=checksum(records/f'long-next-{c}-{g}.json') or max(t['joint'],t['error'])>1e-10 or
                    result['prices']['profiles'][2*i:2*i+2]!=[t['root'],t['suffix']]):
                raise ValueError('invalid phase split')
            name=f'{LABELS[c]}・{g.upper()}'
            link=f'<a href="study157-{c}-{g}.html">{name}</a>'
            for k in TESTS:
                d=contrast(p['root'],p['suffix']) if k=='versus' else contrast(p[k],original)
                vals=[mean(d[f][2*i:2*i+2]) for f in FIELDS]
                panels[k].append((name,vals))
                print('SPLIT_SCORE',c,g,k,*[round(v,7) for v in vals])
            times.append(f'<tr><td>{link}</td><td>{t["missing"]:,} / {t["total"]:,}</td><td>{t["missing"]/t["total"]:.2%}</td>'
                         f'<td>{t["sparse"]:,}</td><td>{t["max_change"]:.2%}</td><td>{1000*t["seconds"]:.1f}</td></tr>')
    body=[]
    for k,pairs in panels.items():
        rows=[]
        for name,v in pairs:
            cells=''.join(f'<td class="{"good" if x<0 else "bad" if x>0 else ""}">{x:+.7f}</td>' for x in v[:4])
            rows.append(f'<tr><td>{name}</td>{cells}<td>{v[4]:+.7f}</td></tr>')
        wins=[sum(v[i]<0 for _,v in pairs) for i in range(4)]
        print('SPLIT_WINS',k,wins)
        rows.append('<tr class="wins"><td>改善した学習</td>'+''.join(f'<td>{n} / {len(pairs)}</td>' for n in wins)+'<td></td></tr>')
        body.append(f'<tbody id="{k}"'+('' if k=='root' else ' hidden')+'>'+''.join(rows)+'</tbody>')
    options=''.join(f'<option value="{k}">{x} − {y}</option>' for k,(x,y) in TESTS.items())
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>同じ学習を二期間に分ける</title><style>
body{{font:15px/1.55 system-ui;max-width:1150px;margin:17px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.35rem}}h2{{font-size:1.1rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:10px}}th,td{{padding:6px;text-align:right;border-bottom:1px solid #d9e3e9}}th:first-child,td:first-child{{text-align:left}}th{{background:#eaf2f7}}.wins{{background:#edf6f6;font-weight:600}}.good{{color:#00634c}}.bad{{color:#a33b19}}</style>
<a href="./">進捗とLarge</a>　<a href="study156.html">2本の合成</a>　<a href="study152.html">採点条件</a>
<h1>1本の学習を1〜81回と82〜241回に分ける</h1>
<p>初めの81回が通常の平均に占める重みは初手で3.84%。その後は本人の到達率でも変わります。通常と同じ重みで行動確率の平方根を平均し、二乗して合計を1に戻す方法と、後半160回だけを使う方法を比較します。</p>
<label>比較 <select id="base">{options}</select></label>
<div><table><thead><tr><th>3人・条件・学習</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ絶対差</th><th>Δ偏り</th><th>ΔOpen−Fold</th></tr></thead>{''.join(body)}</table></div>
<p>単位bb、緑は減少。逸脱はPF NashConv。独立した240回学習の継続先と混合手を固定し、同じ24ボード×2組で比較。各行は2組の平均です。</p>
<h2>後半に観測できない応答と実レンジ</h2>
<div><table><thead><tr><th>条件・学習</th><th>本人到達ゼロ / 全件</th><th>割合</th><th>選ばない行動あり</th><th>平方根の最大変化</th><th>処理ms</th></tr></thead><tbody>{''.join(times)}</tbody></table></div>
<p>件数は手番と手の組。後半に本人が一度もその局面へ進まなければ、後半だけの戦略ではその手に通常の応答を残します。「選ばない行動あり」は後半の本人到達が正で一部の行動が0の件数。最大変化は通常の確率との差です。</p>
<p>時間は保存済みの両時点を読み取り平方根平均を計算・保存するまで。81回時点を別途保存する費用は含みません。8人の木と保存解は変更していません。</p>
<script>const b=document.getElementById('base');b.onchange=()=>{{for(const row of document.querySelectorAll('tbody[id]'))row.hidden=row.id!==b.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(render(a.records,a.cases),encoding='utf-8')
