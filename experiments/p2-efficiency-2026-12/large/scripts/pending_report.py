"""Display the price and quality of the native combined endpoint without conflating the holdouts."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from rebank_report import CONTROLS,NAMES,delta
from rebank import SEEDS,LABELS,load,checksum


BASES={**CONTROLS,'ahead':'次の平均＋配分'}


def page(records,cases):
    times=[]
    tabs={k:[] for k in BASES}
    mins=[]
    drifts=[]
    for c in cases:
        ref=records/f'rebank-{c}.json'
        base=load(ref)['samples']
        training=[load(records/f'pending-residual-{c}-{g}.json') for g in 'ab']
        for t in training:
            minima=t['proof']['coverage']
            if any(x<1 for x in minima) or t['proof']['error']>1e-10:
                raise ValueError('missing live exposure or unmatched PF')
            mins.append(t['ratio'])
            drifts.append(t['proof']['error'])
            times.append(f'<tr><td><a href="study148-{c}-{t["learner"]}.html">{NAMES[c]}・{t["seed"]}</a></td>'
                         f'<td>{minima[0]} / {minima[1]} / {minima[2]}</td><td>{(t["project"]+t["match"])*1000:.3f}</td>'
                         f'<td>{t["save"]*1000:.3f}</td><td>{t["full"]*1000:.2f}</td><td>{100*t["ratio"]:.2f}%</td></tr>')
        for k in LABELS:
            scores=load(records/f'pending-grade-{c}-{k}.json')
            if scores['source']!=checksum(ref) or scores['replay']['profiles'][:2]!=[t['out'] for t in training]:
                raise ValueError('wrong scoring source')
            who={'new':'新','old':'元'}[k]
            for mode in BASES:
                panel={'ahead':scores['samples'],'ref':base[k][mode]}
                fixed=[delta(panel,'ref',cohort) for cohort in LABELS]
                fields=[*fixed[0][:2],*fixed[0][2:4],*fixed[1][2:4]]
                def cell(x):
                    color='good' if mean(x)<0 else 'bad'
                    return f'<td class="{color}">{mean(x):+.6f} <small>{sum(v<0 for v in x)}/4</small></td>'
                tabs[mode].append(f'<tr><td>{NAMES[c]}・{who}</td>'+''.join(map(cell,fields))+'</tr>')
                print(c,k,mode,' '.join(f'{mean(x):+.6f}({sum(v<0 for v in x)})' for x in fields),
                      'signed',*[f'{mean(x[4]):+.6f}' for x in fixed])
    buttons=''.join(f'<option value="{key}">{name}</option>' for key,name in BASES.items())
    panels=''.join(f'<section id="{key}"><h2>残りの重みで補正 − {BASES[key]}</h2><div><table><thead><tr><th>条件と継続先</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>元・絶対差</th><th>元・偏り</th><th>新・絶対差</th><th>新・偏り</th></tr></thead><tbody>{"".join(tab)}</tbody></table></div></section>' for key,tab in tabs.items())
    print('COST_RANGE',min(mins),max(mins),'MAX_ERROR',max(drifts))
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>応答の補正量を調整</title><style>
body{{font:15px/1.6 system-ui;max-width:1100px;margin:18px auto;padding:0 12px;color:#18394b}}a{{color:#165a80}}h1{{font-size:1.45rem}}h2{{font-size:1.15rem}}select{{font:inherit;padding:4px}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}}div{{overflow:auto}}th,td{{padding:7px 4px;text-align:right;border-bottom:1px solid #d4e0e6}}th:first-child,td:first-child{{text-align:left}}th{{background:#ebf3f6}}small{{color:#586e79}}.good{{color:#00634c}}.bad{{color:#a33b19}}section:not(:first-of-type){{display:none}}</style>
<a href="./">進捗とLarge</a>　<a href="study145.html">平均PFの先取り</a>　<a href="study147.html">継続先と固定手</a>
<h1>次の平均で取り込む応答を差し引く</h1>
<p>自分に手番が戻り、現在の選択が1つに絞られたとき、次の平均に入る分を引いて残りだけ補正。逆向きの移動と釣り合う分に限り、その後、行動ごとの総量を保ちながらハンドを配分します。</p>
<label>比較対象　<select id="base">{buttons}</select></label>{panels}
<p>数値は差（bb）、緑は改善。小さい数字は2学習×2組のうち改善した数。逸脱はPF NashConv。元と新はそれぞれ別学習したHU・3人表で、どちらの採点にも両方の学習から選んだ混合手を使います。偏りは席ごとのOpen−Foldの平均の絶対値を集計します。</p>
<h2>レンジと時間（ms）</h2>
<div><table><thead><tr><th>実レンジ比較</th><th>本人到達 0 / 一部 / 全部</th><th>先取り＋補正</th><th>PF保存</th><th>実際の追加1回</th><th>保存込み比</th></tr></thead><tbody>{''.join(times)}</tbody></table></div>
<p>到達は補正候補となる判断と手の延べ数です。本人が到達しない手には次の平均が新しい情報を加えません。全手の別計算との最大確率差は{max(drifts):.2e}。比は通常の追加1反復に対する費用で、求解全体の短縮率ではありません。8人の入力と解は変更していません。</p>
<script>const b=document.querySelector('#base');function show(){{for(const s of document.querySelectorAll('section'))s.style.display=b.value===s.id?'block':'none'}}b.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf-8')
