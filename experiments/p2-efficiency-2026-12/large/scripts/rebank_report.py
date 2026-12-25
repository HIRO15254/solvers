"""Keep the candidate, draw and training fixed; change continuation and selection separately."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from rebank import SEEDS,LABELS,load,checksum


CONTROLS={'following':'次の平均','all':'現在の平均','both':'従来の補正'}
NAMES={'N3':'3人60bb','N4':'4人120bb'}


def delta(panel,control,cohort):
    def metrics(x):
        return [x['conv'],x['held'],x[cohort]['absolute'],x[cohort]['bias'],x[cohort]['signed']]
    result=[]
    for a,b in zip(panel['ahead'],panel[control],strict=True):
        if (a['learner'],a['draw'])!=(b['learner'],b['draw']) or a[cohort]['seat'].keys()!=b[cohort]['seat'].keys():
            raise ValueError('unpaired scores')
        result.append([x-y for x,y in zip(metrics(a),metrics(b),strict=True)])
    if len(result)!=4:
        raise ValueError('missing sample')
    return list(zip(*result,strict=True))


def page(records,cases):
    data={c:load(records/f'rebank-{c}.json') for c in cases}
    lines=[]
    for c,t in data.items():
        if t['control']!=checksum(records/f'ahead-flow-{c}.json') or t['seed']!=SEEDS[c]:
            raise ValueError('control changed')
        counts=[sum(t['counts'][k].values()) for k in LABELS]
        lines.append(f'{NAMES[c]}：固定対象（席×クラス）{counts[0]} → {counts[1]}、<a href="study147-{c}.html">採点元のレンジ</a>・<a href="study146-{c}-a.html">学習A</a>・<a href="study146-{c}-b.html">学習B</a>')
        row=t['samples']['new']['all'][0]
        seats=[]
        for s in sorted(set(t['counts']['old'])|set(t['counts']['new']),key=int):
            a,b=[set(row[k]['seat'].get(s,{}).get('classes',[])) for k in LABELS]
            seats.append(f'{"BTN SB BB CO".split()[int(s)]} {len(a)} → {len(b)}（共通 {len(a&b)}）')
        lines.append('　'+' ／ '.join(seats))
    blocks=[]
    for key,label in CONTROLS.items():
        parts=[]
        for c,t in data.items():
            for k,name in zip(LABELS,('元','新'),strict=True):
                for h,hand in zip(LABELS,('元','新'),strict=True):
                    d=delta(t['samples'][k],key,h)
                    print(c,key,k,h,' '.join(f'{mean(a):+.6f}({sum(x<0 for x in a)})' for a in d),flush=True)
                    cells=''.join(f'<td class="{"good" if mean(a)<0 else "bad"}">{mean(a):+.6f} <small>{sum(x<0 for x in a)}/4</small></td>' for a in d[:4])
                    parts.append(f'<tr><td>{NAMES[c]}</td><td>{name}</td><td>{hand}</td>{cells}<td>{mean(d[4]):+.6f}</td></tr>')
        blocks.append(f'<section id="{key}"><h2>次の平均＋配分 − {label}</h2><div><table><thead><tr><th>条件</th><th>継続先</th><th>固定手</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ固定絶対差</th><th>Δ席別偏り</th><th>Δ符号付き</th></tr></thead><tbody>{"".join(parts)}</tbody></table></div></section>')
    buttons=''.join(f'<option value="{k}">{v}</option>' for k,v in CONTROLS.items())
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>学習し直した継続先で比較</title><style>
body{{font:15px/1.65 system-ui;max-width:1100px;margin:20px auto;padding:0 12px;color:#1b384b}}a{{color:#165a80}}h1{{font-size:1.4rem}}h2{{font-size:1.15rem}}select{{font:inherit;padding:4px}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}}div{{overflow:auto}}th,td{{padding:6px;text-align:right;border-bottom:1px solid #d4e0e6}}th:first-child,td:first-child{{text-align:left}}th{{background:#ebf3f6}}tr:nth-child(4n+1) td{{border-top:2px solid #a2becd}}small{{color:#586e79}}.good{{color:#00634c}}.bad{{color:#a33b19}}section:not(:first-of-type){{display:none}}</style>
<a href="./">進捗とLarge</a>　<a href="study146.html">6つの木での比較</a>
<h1>Postflopを学習し直しても同じ結果になるか</h1>
<p>比較するPFと採点ボードは固定。「継続先」は独立に学習したHU戦略と3人表の組です。「固定手」は別学習したPFでOpen 10〜90%の手とその重み。元と新を入れ替え、どちらで結果が変わるのかを切り分けます。</p>
<label>比較対象　<select id="base">{buttons}</select></label>
{''.join(blocks)}
<p>単位はbb。緑は減少、右の小さい数字は2学習×2組のうち減少した数。符号付きはOpen−Foldの変化なので、減少が改善とは限りません。席別偏りは各席で符号付き平均を取ってから絶対値を集計。逸脱とHeldは固定手の選び方には依存しません。</p>
<p>{'<br>'.join(lines)}</p>
<p>3人では「現在の平均」と比べた固定絶対差が、どちらの継続先でも元の固定手なら改善、新しい固定手なら悪化します。4人では新しい固定手を使うと、同じ比較で席別偏りの増減が継続先によって逆になります。1組の固定手だけで採否を決めません。</p>
<p>3人は24枚、4人は48枚を各2組。元・新ともに同じ学習予算で、継続戦略を作る乱数のみ変更。採点元のレンジは独立に混合手を選ぶためのもので、正解レンジではありません。8人の木や保存解は変更していません。</p>
<script>const b=document.querySelector('#base');function show(){{for(const s of document.querySelectorAll('section'))s.style.display=b.value===s.id?'block':'none'}}b.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf-8')
