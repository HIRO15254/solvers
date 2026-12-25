"""Compare user-visible release outputs and wall time without instrumenting the solver."""
from argparse import ArgumentParser
from pathlib import Path

from release_packed import PLANS,load
from used_rows_report import header,cell


LABELS={'3a':'3人60bb・1組目','3b':'3人60bb・2組目','4a':'4人120bb・1組目','4b':'4人120bb・2組目',
        'river':'Riverのみ・3段','early':'Flop・Turn・平均到達','none':'相手別分類なし'}


def page(root,cases):
    data={c:load(root/f'release-packed-{c}.json') for c in cases}
    table=header('実レンジ・行動EV','順番','判断','行動EV数','通常 秒','併用 秒','時間差','NashConv/人','Held/人')
    for c,t in data.items():
        p=t['proof']
        if t['binaries']!=data[cases[0]]['binaries'] or (t['seats'],t['seed'],t['order'])!=PLANS[c]:
            raise ValueError('changed release trial')
        table+=f'<tr><td><a href="study144-{c}.html">{LABELS[c]}</a></td><td>{t["order"]}</td>'
        table+=f'<td>{p["header"]["count"]}</td><td>{p["values"]:,}</td>'
        table+=''.join(f'<td>{t["time"][k]["wall"]:.3f}</td>' for k in 'AB')
        table+=cell(t['delta'])+f'<td>{p["conv"]:.6f}</td><td>{p["held"]:.6f}</td></tr>'
    totals=[]
    for key in ('3','4'):
        if not all(key+g in data for g in 'ab'):
            continue
        pair=[data[key+g] for g in 'ab']
        a,b=[sum(t['time'][k]['wall'] for t in pair) for k in 'AB']
        totals.append(f'{key}人2組合計 {a:.2f} → {b:.2f}秒（{100*(b/a-1):+.2f}%）')
    print('RELEASE_TOTAL',totals,flush=True)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>通常のsolveでの比較</title>
<style>body{{font:15px/1.65 system-ui;color:#173649;padding:16px;margin:auto;max-width:1060px}}a{{color:#15668a}}h1{{font-size:1.5rem}}h2{{font-size:1.17rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:6px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf3f7}}.faster{{color:#00644e}}.slower{{color:#98360f}}p{{margin:10px 0}}</style>
<a href="./">進捗とLarge</a>　<a href="study143.html">8人での部分計測</a>　<a href="study137.html">計測用ビルド</a>
<h1>通常のsolveで比較：勝敗順とFold・Callの同時精算</h1>
<p>計測用の変更なしで作った2つのrelease版を使用。Aは通常、Bは高速化候補。3スレッドで起動から両pass・評価・ファイル保存を経てプロセスが終了するまでの時間です。表示している{len(data)}組で全判断・全169手の保存戦略と行動EV、第一passの戦略、全席の評価が一致しました。</p>
<p><strong>{'　／　'.join(totals)}</strong></p>
<div>{table}</tbody></table></div>
<h2>対象とした範囲</h2>
<p>60bbは通常ブラインドでレーキなし、120bbは1/1/1・5% 4bb上限の1点切り上げ。各2組は16分位、4段、低SPRは2段、32枚で第一2＋最終8反復。別に3人で相手のレンジを使うストリートと段数を変えた短い条件も比較します。独立した学習間の優劣ではなく、同一入力の結果が変わらないかを見るための試験です。</p>
<p>短い学習のため、実戦向けの収束したレンジではありません。評価16枚、数値はbb。Heldは分割標本による推定なので負にもなります。8人の保存戦略や既定の計算方法は変更していません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=PLANS)
    a=p.parse_args()
    a.out.write_text(page(a.root,a.cases),encoding='utf-8')
