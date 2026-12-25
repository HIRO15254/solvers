"""Show order reversals and tree-size effects without estimating full Large wall time."""
from argparse import ArgumentParser
import html
from pathlib import Path

from ordered_train import load
from real_sibling import times


def panel(a):
    r=load(a.record)
    rows=r['samples']
    parts={x['z']:[] for x in rows}
    for x in rows:
        parts[x['z']].append(x)
    if len(parts)!=8 or times(rows)!=r['total'] or r['decisions']!=24764:
        raise ValueError('incorrect sample')

    def line(key,items):
        totals=times(items)
        if key is None:
            label='合計'
        else:
            t=items[0]
            if r['by_leaf'][str(key)]!=totals:
                raise ValueError('different leaf timing')
            path=html.escape(' → '.join(t['path']))
            label=f'<details><summary>地点 {key}・{t["nodes"]:,}ノード・SPR {t["spr"]:.2f}</summary>{path}</details>'
        cells=[]
        for i,seed in enumerate((13301,13302)):
            sub=[t for t in items if t['seed']==seed]
            if len(sub)*2!=len(items) or any(t['order']!=[i,1-i,1-i,i] for t in sub):
                raise ValueError('incomplete or reordered samples')
            if key is None and r['by_seed'][str(seed)]!=times(sub):
                raise ValueError('different seed totals')
            cells.append(times(sub)['delta'])
        cells.append(totals['delta'])
        ms=[totals[k]/1e6 for k in ('base_ns','reuse_ns')]
        return f'<tr><td>{label}</td><td>{ms[0]:.3f}</td><td>{ms[1]:.3f}</td>'+''.join(
            f'<td class="{"short" if v<0 else "long"}">{v:+.2f}%</td>' for v in cells)+'</tr>'

    body=''.join(line(k,v) for k,v in sorted(parts.items(),key=lambda t:-t[1][0]['nodes']))
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Large・HUの分位再利用の実測</title>
<style>body{{font:15px/1.6 system-ui;color:#1b384b;padding:16px;margin:auto;max-width:1100px}}a{{color:#136188}}h1{{font-size:1.48rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:7px;border-bottom:1px solid #cedee7}}td:first-child,th:first-child{{text-align:left;white-space:normal;min-width:20em;max-width:30em}}th,tfoot{{background:#ebf3f7;font-weight:600}}.short{{color:#00644e}}.long{{color:#98360f}}summary{{cursor:pointer}}p{{margin:9px 0}}</style>
<a href="./">進捗とLargeの実レンジ</a>　<a href="study132.html">3人・4人の実求解</a>
<h1>8人LargeのHU走査では、安定した短縮を確認できず</h1>
<p>元のPF {r['decisions']:,}判断を変えず、HU {r['hu']:,}地点を部分木の大きさで並べ、両端を含め8地点を選びました。地点名からPF経路を確認できます。時間は両組合計の走査だけ。増減率は再利用÷通常−1で、マイナスが短縮です。</p>
<div><table><thead><tr><th>HU地点</th><th>通常 ms</th><th>再利用 ms</th><th>組1</th><th>組2</th><th>合計</th></tr></thead><tbody>{body}</tbody><tfoot>{line(None,rows)}</tfoot></table></div>
<p>1,000回時点のPFから参加者とFold済みのカードを考慮した到達量を計算。第一passのPFから地点別のフロップ分類を再構築しました。HUは保存済み1,000回の状態ではなく、各地点で8ボードの更新を一度行ってから比較しています。</p>
<p>新しい8ボードずつ、両席で組1は通常→再利用→再利用→通常、組2は逆順。全16組で毎ボードの根の価値、更新後悔・平均加算の照合値が一致。別の照合走査で少なくとも{r['checked_at_least']:,}判断の該当コンボの分類も全件一致しました。</p>
<p>地点の頻度による加重はしていません。入力の読込、到達量計算、戦略の用意、照合時間も除いています。全体の求解時間や収束速度を示す値ではないため、Largeには適用しません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('record',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(panel(a),encoding='utf-8')
