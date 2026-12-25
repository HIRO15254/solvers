"""Show unadjusted convergence and marginal change from full PF adjustment as distinct comparisons."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from long_next import CASES,checksum,difference,load


LABELS={'B':'100bb 3x','I':'80bb Ante 3x'}
MODES={'following':'通常の追加1回と比較','all':'同じ反復数の平均と比較','full':'補正後の値','raw':'補正前の値'}
FIELDS=('conv','held','absolute','bias','signed')


def make(records,cases):
    pieces={k:[] for k in MODES}
    times=[]
    for c in cases:
        grade=load(records/f'long-grade-{c}.json')
        early=records/f'full-grade-{c}.json'
        before=load(early)
        short=load(records/f'ahead-flow-{c}.json')['paired']
        short['full']=before['samples']
        if (checksum(early)!=grade['early'] or before['reference']!=checksum(records/f'ahead-flow-{c}.json') or
                any(difference(grade['paired'][k],short[k])!=grade['horizon'][k] for k in ('all','following','full'))):
            raise ValueError('inconsistent short and long evidence')
        for i,g in enumerate('ab'):
            fp=records/f'long-next-{c}-{g}.json'
            t=load(fp)
            ref=records/f'full-next-{c}-{g}.json'
            if checksum(fp)!=grade['training'][i] or t['source']!=checksum(ref):
                raise ValueError('incorrect timing source')
            name=f'{LABELS[c]}・{g.upper()}'
            link=f'<a href="study151-{c}-{g}.html">{name}</a>'
            times.append(f'<tr><td>{link}</td><td>{t["seed"]}</td><td>{1000*(t["head"]+t["adjust"]):.3f}</td>'
                         f'<td>{1000*t["total"]:.3f}</td><td>{1000*t["actual"]:.2f}</td><td>{t["ratio"]:.2%}</td></tr>')
            for key,output in pieces.items():
                for steps,src in ((80,short),(240,grade['paired'])):
                    if key in ('full','raw'):
                        rows=src['all' if key=='raw' else key]
                        vals=[mean(r[k] for r in rows if r['learner']==i) for k in FIELDS]
                        cells=''.join(f'<td>{v:.6f}</td>' for v in vals)
                    else:
                        d=difference(src['full'],src[key])
                        if d!=(before['deltas'] if steps==80 else grade['impact'])[key]:
                            raise ValueError('different comparison')
                        vals=[mean(d[k][2*i:2*i+2]) for k in FIELDS]
                        cells=''.join(f'<td class="{"good" if v<0 else "bad" if v>0 else ""}">{v:+.6f}</td>' for v in vals[:4])+f'<td>{vals[4]:+.6f}</td>'
                    print('HORIZON',c,g,key,steps,*[round(x,7) for x in vals])
                    title=f'<td rowspan="2">{link}</td>' if steps==80 else ''
                    output.append(f'<tr>{title}<td>{steps}</td>{cells}</tr>')
    options=''.join(f'<option value="{k}">{v}</option>' for k,v in MODES.items())
    body=''.join(f'<tbody id="{k}"'+('' if k=='following' else ' hidden')+'>'+''.join(v)+'</tbody>' for k,v in pieces.items())
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>80回と240回で補正を比較</title><style>
body{{font:15px/1.6 system-ui;max-width:1100px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.4rem}}h2{{font-size:1.1rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:10px}}th,td{{padding:6px;text-align:right;border-bottom:1px solid #dae3e8}}th:first-child,td[rowspan],#times td:first-child{{text-align:left}}th{{background:#eaf2f7}}tbody[id] tr:nth-child(even){{background:#f5f8fa}}.good{{color:#00634c}}.bad{{color:#a33b19}}</style>
<a href="./">進捗とLarge</a>　<a href="study150.html">6つの木の短期比較</a>
<h1>学習を3倍に延ばしても補正の効果は残るか</h1>
<p>3人の2条件。最初の学習結果、3人の固定表、独立の採点先と評価する混合手を揃え、最終段階を80回と240回で比較します。各行は同じ24ボード×2組の平均です。</p>
<label>表示 <select id="base">{options}</select></label><span id="note"></span>
<div><table><thead><tr><th>条件・学習</th><th>回数</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>Open−Fold</th></tr></thead>{body}</table></div>
<p>単位bb。逸脱はPF NashConv。混合手は別学習でOpenが10〜90%の手に固定。各手の絶対差と席平均の絶対値（偏り）を区別します。Open−Foldは正ならOpen寄り。Heldは別の組で選んだ応答の利得で負になることがあります。</p>
<h2>240回の学習終了時点での追加費用（ms）</h2>
<div><table id="times"><thead><tr><th>実レンジ</th><th>学習seed</th><th>計算のみ</th><th>保存込み</th><th>通常の追加1回</th><th>保存込み比</th></tr></thead><tbody>{''.join(times)}</tbody></table></div>
<p>先取りと全量補正はPF出力だけを変えます。継続先を固定した比較で、Postflopの収束や8人での効果は測っていません。リンク先で各学習の6戦略を比較できます。</p>
<script>const b=document.querySelector('#base');function update(){{for(const t of document.querySelectorAll('tbody[id]'))t.hidden=t.id!==b.value;document.getElementById('note').textContent=['raw','full'].includes(b.value)?'　各時点の値':'　補正後 − 比較対象。緑は低下、赤は増加。'}}b.onchange=update;update();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(make(a.records,a.cases),encoding='utf-8')
