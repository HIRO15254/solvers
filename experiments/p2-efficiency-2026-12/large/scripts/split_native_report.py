"""Direct export timing and out-of-training grades; no projected extrapolation to eight players."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from split_native import checksum,load


def render(records):
    costs=[]
    panels={k:[] for k in ('following','all','raw')}
    for c,label in [('N3','3人60bb'),('N4','4人120bb Ante')]:
        fp=records/f'ahead-flow-{c}.json'
        ref=load(fp)
        score=load(records/f'split-native-grade-{c}.json')
        if score['ref']!=checksum(fp):
            raise ValueError('control mismatch')
        for i,g in enumerate('ab'):
            path=records/f'split-native-{c}-{g}.json'
            t=load(path)
            if (score['training'][i]!=checksum(path) or score['prices']['profiles'][i]!=t['output'] or
                    t['source']!=checksum(records/f'pf-lookahead-{c}-{g}.json')):
                raise ValueError('mismatched timing and scores')
            link=f'<a href="study163-{c}-{g}.html">{label}・{t["seed"]}</a>'
            ms=''.join(f'<td>{1000*t[k]:.3f}</td>' for k in ('capture','compute','save','cost','extra'))
            costs.append(f'<tr><td>{link}</td><td>{t["cut"]} / {t["end"]}</td><td>{t["snapshot_bytes"]/1024:.1f}</td>{ms}<td>{t["ratio"]:.2%}</td></tr>')
            for k,items in panels.items():
                def average(points,f):
                    sample=[x[f] for x in points if x['learner']==i]
                    if len(sample)!=2:
                        raise ValueError('incomplete evaluation')
                    return mean(sample)
                vals=[average(score['rows'],f)-(average(ref['paired'][k],f) if k!='raw' else 0.)
                      for f in ('conv','held','absolute','bias','signed')]
                if k!='raw':
                    print('NATIVE_VS',c,g,k,*[round(x,7) for x in vals])
                cells=''.join(f'<td class="{"" if k=="raw" or j==4 or x==0 else "better" if x<0 else "worse"}">{x:+.6f}</td>' for j,x in enumerate(vals))
                items.append(f'<tr><td>{label}・{t["seed"]}</td>{cells}</tr>')
    html=''.join(f'<tbody id="{k}"'+('' if k=='following' else ' hidden')+'>'+''.join(rows)+'</tbody>' for k,rows in panels.items())
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>二期間補正の直接計測</title><style>
body{{font:15px/1.5 system-ui;max-width:1200px;margin:16px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}h2{{font-size:1.1rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{margin:10px 0;width:100%;font-size:14px;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:6px;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf2f6}}.worse{{color:#9a3719}}.better{{color:#006345}}</style>
<a href="./">進捗とLarge</a>　<a href="study161.html">長期の結果</a>
<h1>二期間の補正か、通常の追加1反復か</h1>
<p>3人60bbは2.5倍Open・レーキなし、4人120bb Anteは3倍Open。終点の1回前までに得た戦略から次の平均PFを計算し、二期間の平方根平均と初手の総量維持を直接適用。実際に1回進めたPFとも比べます。</p>
<label>精度 <select id="mode"><option value="following">補正 − 実際に1回追加</option><option value="all">補正 − 追加前の通常</option><option value="raw">補正の実測値</option></select></label>
<div><table><thead><tr><th>条件・学習</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>Open−Fold</th></tr></thead>{html}</table></div>
<p>単位bb、差は緑が減少。独立した学習の継続先と混合手を固定。各学習で3人は24ボード×2組、4人は48ボード×2組の平均です。</p>
<h2>追加費用の比較（ms）と実レンジ</h2>
<div><table><thead><tr><th>比較レンジ</th><th>序盤 / 終点</th><th>値のKiB</th><th>記録</th><th>計算</th><th>保存</th><th>合計</th><th>追加1回</th><th>合計 / 追加1回</th></tr></thead><tbody>{''.join(costs)}</tbody></table></div>
<p>記録は序盤の累積値の複製で、値の容量は行ごとの管理領域を除いたものです。計算とPF出力を加え、実際の次の1回と比較します。照合用の序盤ファイル作成は別枠。学習全体がこの比率で速くなるという意味ではなく、追加1回のHU更新や再開用状態は得られません。</p>
<script>const m=document.getElementById('mode');m.onchange=()=>{{for(const b of document.querySelectorAll('tbody[id]'))b.hidden=b.id!==m.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records),encoding='utf-8')
