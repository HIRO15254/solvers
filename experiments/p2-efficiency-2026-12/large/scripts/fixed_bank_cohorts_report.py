"""Tree means and learner counts, never treating re-evaluations as new training runs."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from fixed_bank_cohorts import LABELS,FIELDS,load,checksum
from used_rows_report import header


NAMES=('NashConv/人','Held/人','固定絶対差','符号付き','席別偏り')
CONTROLS={'all':'通常保存','following':'追加1反復'}


def delta(x):
    return f'<td class="{"plus" if x>0 else "minus"}">{x:+.6f}</td>'


def compare(data,key):
    title=f'<h2>補正 − {CONTROLS[key]}</h2>'
    table=header('木・実レンジ','固定手','NashConv/人','Held/人','固定絶対差','符号付き（対照 → 補正）','席別偏り')
    for c,d in data.items():
        url=('holdout-transfer-' if c.startswith('N') else 'joint-')+c+'.html'
        base=d['summary'][key]
        trial=d['summary']['both']
        count=sum(d['counts'].values())
        table+=f'<tr><td><a href="{url}">{LABELS[c]}</a></td><td>{count}{" ※" if not min(d["counts"].values()) else ""}</td>'
        for f in FIELDS:
            if f=='signed':
                table+=f'<td>{base[f]:+.5f} → {trial[f]:+.5f}</td>'
            else:
                table+=delta(trial[f]-base[f])
        table+='</tr>'
    table+='<tr><th>改善した学習</th><td></td>'
    for f in FIELDS:
        if f=='signed':
            table+='<td>—</td>'
            continue
        wins=0
        for d in data.values():
            for i in (0,1):
                def avg(k):
                    return mean(r[f] for r in d['paired'][k] if r['learner']==i)
                wins+=avg('both')<avg(key)
        table+=f'<th>{wins}/{len(data)*2}</th>'
    return title+'<div>'+table+'</tr></tbody></table></div>'


def sensitivity(data):
    table=header('固定手の選び方','絶対差 vs 通常','絶対差 vs 追加','偏り vs 通常','偏り vs 追加')
    for name,prefix in [('本人の通常保存','own_'),('もう一方の学習','other_'),('採点用の別学習','')]:
        table+=f'<tr><td>{name}</td>'
        for f in ('absolute','bias'):
            for key in CONTROLS:
                n=sum(r['summary']['both'][prefix+f]<r['summary'][key][prefix+f] for r in data.values())
                table+=f'<td>{n}/{len(data)}</td>'
        table+='</tr>'
    return '<h2>混合手の選び方を変えると何種類の木で改善するか</h2><div>'+table+'</tbody></table></div>'


def page(root):
    data=load(root/'fixed-bank-cohorts.json')
    if list(data)!=list(LABELS) or any(checksum(root/v['source'])!=v['sha256'] for v in data.values()):
        raise ValueError('missing or changed source')
    comparisons=''.join(compare(data,c) for c in CONTROLS)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>6種類の木での転用性</title>
<style>body{{max-width:1050px;margin:auto;padding:16px;font:14px/1.6 system-ui;color:#213647}}a{{color:#075e80}}h1{{font-size:1.45rem}}h2{{font-size:1.14rem;margin:18px 0 6px}}div{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}}td,th{{text-align:right;border-bottom:1px solid #d0dde3;padding:5px 7px}}th{{background:#ebf4f8}}td:first-child,th:first-child{{text-align:left}}.minus{{color:#00644e}}.plus{{color:#9a3a11}}p{{margin:8px 0}}</style>
<a href="./">進捗とLarge</a>　<a href="study108.html">3・4人の既存条件</a>　<a href="study131.html">新しい2条件</a>　<a href="study138.html">精算の高速化</a>
<h1>保存時のレンジ補正は、別の木でも効くか</h1>
<p>通常保存に比べてNashConv/人は12学習全てで低下。別学習で固定した手の偏りが減ったのは7学習にとどまりました。既にある6種類の木の再集計で、新たに学習した結果ではありません。</p>
<p>各木2学習 × 2回の独立採点の平均。各戦略を同じ別学習のHU・3人表につなぎ、その別学習でOpen率10〜90%の席と手を固定しました。緑のマイナスが改善、茶のプラスが悪化（bb）。符号付きはOpen−Foldの実数値で、席別偏りは各席の平均の絶対値を重み付きで集計します。</p>
{comparisons}
<p>※ 4人150bbはCO 3件、BTN 0件。BTNの誤差は不明で、ゼロとしていません。NashConvとHeldは全席を含みます。後ろ2行が補正式を決めた後に試した条件。どちらも追加1反復よりNashConvがわずかに大きくなりました。</p>
{sensitivity(data)}
<p>補正は最終反復の後悔値で行動の割当を見直し、合計頻度を保つよう手ごとに配分する処理です。保存込みの計算費は次の1反復の1.68〜2.41%。1反復の代わりになるとも、8人でも同じ効果があるとも判断できません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(page(a.records),encoding='utf-8')
