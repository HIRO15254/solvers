"""Test reach proportionality versus an equal-volume treatment, the prior treatment, and doing nothing."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from long_report import LABELS
from mature_parts import CASES,FIELDS,checksum,contrast,load


BASE={'following':'通常241回','balance':'元の交換','uniform':'同量の一律縮小'}


def display(records,cases):
    deltas={k:[] for k in BASE}
    costs=[]
    for c in cases:
        source=records/f'long-cross-{c}.json'
        raw=load(source)['matrix']['240']['240']['240']
        prior=load(records/f'mature-grade-{c}.json')
        meta=records/f'scaled-parts-{c}.json'
        new=load(records/f'scaled-grade-{c}.json')
        if (new['source']!=checksum(source) or prior['source']!=new['source'] or new['exports']!=checksum(meta) or
                any(new['prices'][k]!=prior['prices'][k] for k in ('binary','sha256','threads','eval_seed','eval_boards'))):
            raise ValueError('different pricing')
        options={**new['panel'],'balance':prior['panel']['balance'],'following':raw['following']}
        for k in BASE:
            for a,b in zip(options['scaled'],options[k],strict=True):
                for f in ('classes','weight'):
                    if {s:p[f] for s,p in a['seat'].items()}!={s:p[f] for s,p in b['seat'].items()}:
                        raise ValueError('different classes')
            d=contrast(options['scaled'],options[k])
            for i,g in enumerate('ab'):
                vals=[mean(d[f][i*2:i*2+2]) for f in FIELDS]
                deltas[k].append((LABELS[c]+'・'+g.upper(),vals))
                print('SCALED_RESULT',c,g,k,*[round(v,8) for v in vals])
        for t in load(meta):
            v=t['adjusted']
            if (abs(v['total']-t['control']['total'])>1e-10 or v['peak']>t['rate']+1e-12 or
                    t['previous']!=prior['prices']['profiles'][2*'ab'.index(t['learner'])]):
                raise ValueError('control volume changed')
            cells=''.join(f'<td>{t[k]["peak"]*100:.3f}</td>' for k in ('prior','control','adjusted'))
            costs.append(f'<tr><td><a href="study155-{c}-{t["learner"]}.html">{LABELS[c]}・{t["learner"].upper()}</a></td>'
                         f'<td>{t["prior"]["total"]:.4f}</td><td>{v["total"]:.4f}</td>{cells}<td>{t["seconds"]*1000:.1f}</td></tr>')
    groups=[]
    for k,pairs in deltas.items():
        lines=[]
        for name,vals in pairs:
            cells=''.join(f'<td class="{"good" if v<0 else "bad" if v>0 else ""}">{v:+.8f}</td>' for v in vals[:4])
            lines.append(f'<tr><td>{name}</td>{cells}<td>{vals[4]:+.8f}</td></tr>')
        wins=[sum(x[i]<0 for _,x in pairs) for i in range(4)]
        print('WINS',k,wins)
        lines.append('<tr class="wins"><td>改善した学習</td>'+''.join(f'<td>{v} / {len(pairs)}</td>' for v in wins)+'<td></td></tr>')
        groups.append(f'<tbody id="{k}"'+('' if k=='following' else ' hidden')+'>'+''.join(lines)+'</tbody>')
    opts=''.join(f'<option value="{k}">{v}</option>' for k,v in BASE.items())
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>本人到達に比例させる</title><style>
body{{font:15px/1.6 system-ui;max-width:1160px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.4rem}}h2{{font-size:1.1rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:12px}}th,td{{padding:6px 4px;text-align:right;border-bottom:1px solid #d9e3e9}}th:first-child,td:first-child{{text-align:left}}th{{background:#eaf2f7}}.wins{{background:#edf6f6;font-weight:bold}}.good{{color:#00634c}}.bad{{color:#a33b19}}</style>
<a href="./">進捗とLarge</a>　<a href="study154.html">本人と相手の影響</a>　<a href="study153.html">交換と配分</a>
<h1>まれにしか進まない経路での応答の変えすぎを抑える</h1>
<p>元の交換はどの手にも同じ重みを足すので、ほぼOpenしない手ほど、その後の応答が強く変わります。今回は本人の平均到達率に比例して重みを足し、変更率の上限をそろえました。対照は元の交換を、移動した延べコンボ量が同じになるよう一律に縮小したものです。</p>
<label>到達比例 − <select id="base">{opts}</select></label>
<div><table><thead><tr><th>条件・学習</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ絶対差</th><th>Δ偏り</th><th>ΔOpen−Fold</th></tr></thead>{''.join(groups)}</table></div>
<p>単位bb。緑は減少。通常241回のPFから後続の応答だけを変更。別学習240回の継続先と混合手を固定し、同じ24ボード×2組で採点。逸脱はPF NashConv、偏りは席ごとの平均EV差の絶対値を集計したものです。</p>
<h2>移動した量と手ごとの最大変化</h2>
<div><table><thead><tr><th>実レンジ</th><th>元の量</th><th>両案の量</th><th>最大・元</th><th>最大・一律</th><th>最大・比例</th><th>比例の処理ms</th></tr></thead><tbody>{''.join(costs)}</tbody></table></div>
<p>量は本人到達を掛けた延べコンボ、最大は1つの手番と手で移動した確率（ポイント）。処理時間は研究用Pythonで読み書き・検算を含み、学習本体の高速化率ではありません。8人は変更していません。</p>
<script>const b=document.getElementById('base');b.onchange=()=>{{for(const r of document.querySelectorAll('tbody[id]'))r.hidden=r.id!==b.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(display(a.records,a.cases),encoding='utf-8')
