"""Display read-only drift checks separately from independent performance results."""
from argparse import ArgumentParser
from pathlib import Path

from split_forward import KINDS,WINDOWS,load


def build(records):
    r=load(records/'split-forward.json')
    if r['oracle']>1e-10 or [tuple(t['steps']) for t in r['windows']]!=list(WINDOWS):
        raise ValueError('incomplete verification')
    sections=[]
    cost=[]
    for phase in ('total','first','later'):
        rows=[]
        for x in r['windows']:
            a,b,c=x['steps']
            if x['rows']!=24764 or max(x['drift'],x['reconstruction'])>1e-9:
                raise ValueError('changed tree or totals')
            y=x[phase]
            diff=100*(y['first']-y['all'])
            delta=100*(y['first']-y['root'])
            print('FORWARD_CHANGE',phase,b,'pp',round(diff,7),round(delta,7),'movement',round(100*y['movement'],7))
            if phase=='later' and abs(delta)>1e-12:
                raise ValueError('projection changed conditional responses')
            cells=''.join(f'<td>{y[k]:.5%}</td>' for k in KINDS)
            rows.append(f'<tr><td>{a} / {b}</td><td>{b+1}〜{c}</td>{cells}<td class="{"down" if diff<0 else "up" if diff>0 else ""}">{diff:+.6f}</td><td>{y["movement"]:.5%}</td></tr>')
            if phase=='total':
                cost.append(f'<tr><td>{b}</td><td>{x["initial"]:,} / {x["rows"]:,}</td><td>{r["files"][str(a)]["bytes"]/2**20:.2f}</td><td>{x["depth"]}</td><td>{x["math"]:.2f}</td><td>{x["wall"]:.2f}</td><td>{x["drift"]:.2g}</td></tr>')
        sections.append(f'<tbody id="{phase}"'+('' if phase=='total' else ' hidden')+'>'+''.join(rows)+'</tbody>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Largeの保存履歴による検証</title><style>
body{{font:15px/1.55 system-ui;max-width:1150px;margin:17px auto;padding:0 12px;color:#193b4d}}a{{color:#135979}}h1{{font-size:1.35rem}}h2{{font-size:1.07rem}}div{{overflow:auto}}select{{font:inherit;padding:4px}}table{{margin:10px 0;width:100%;font-size:14px;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}}td,th{{border-bottom:1px solid #dce5e7;padding:7px;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf2f6}}.up{{color:#9a3719}}.down{{color:#006345}}</style>
<a href="./">進捗</a>　<a href="solution-large.html">8人の元の解</a>　<a href="study161.html">3・4人の独立評価</a>
<h1>8人Largeの保存履歴：その後の学習にどこまで近いか</h1>
<p><strong>この検査はEVやNashConvの改善を示すものではありません。</strong>比較対象は同じ学習の後続区間で、最終解や正解ではありません。Treeと公開中の解は変えず、候補のPFも保存していません。</p>
<label>対象 <select id="phase"><option value="total">全手番</option><option value="first">本人の初手</option><option value="later">本人の再行動</option></select></label>
<div><table><thead><tr><th>分割 / 終点</th><th>後続区間</th><th>通常との距離</th><th>平方根との距離</th><th>初手維持との距離</th><th>通常比の差（pt）</th><th>通常からの移動幅</th></tr></thead>{''.join(sections)}</table></div>
<p>各手で行動分布の差の絶対値を合計して半分にした距離です。各席の後続区間の到達率で加重し、カード除去は含めません。緑の差は通常より後続に近いことを示します。初手維持は各席の初手で行動別コンボ総数を通常に戻します。</p>
<h2>3時点を一行ずつ読む場合の費用</h2>
<div><table><thead><tr><th>終点</th><th>初手 / 全手番</th><th>序盤保存MiB</th><th>最大深さ</th><th>計算秒</th><th>検査全体秒</th><th>初手のずれ（コンボ）</th></tr></thead><tbody>{''.join(cost)}</tbody></table></div>
<p>プロセスの最大使用メモリは{r["peak_bytes"]/2**20:.1f}MiB（小規模な照合も含む）。計算秒は区間復元・平方根平均・初手補正と再合成の検算。全体秒は3ファイルの読込と後続への距離を含む比較処理で、ファイルの事前ハッシュと学習時の保存費用は含みません。学習処理自体の速度測定ではありません。</p>
<script>const m=document.getElementById('phase');m.onchange=()=>{{for(const b of document.querySelectorAll('tbody[id]'))b.hidden=b.id!==m.value}}</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(build(a.records),encoding='utf-8')
