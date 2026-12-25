"""Distinguish complete-process timings from the progress window and the HU walk."""
from argparse import ArgumentParser
from pathlib import Path

from release_packed import checksum
from release_packed_report import LABELS,PLANS,cell,header,load


def page(root):
    data={key:load(root/f'release-triple-{key}.json') for key in PLANS}
    table=header('レンジ・行動EV','順序','判断','EV数','A 秒','B 秒','実時間差','最終区間差','NC/席','Held/席')
    for key,t in data.items():
        src=root/f'release-packed-{key}.json'
        p=t['proof']
        if (t['binaries']!=data['3a']['binaries'] or (t['seats'],t['seed'],t['order'])!=PLANS[key] or
                checksum(src)!=t['reference'] or p!=load(src)['proof']):
            raise ValueError('changed trial or reference')
        table+=f'<tr><td><a href="study144-{key}.html">{LABELS[key]}</a></td><td>{t["order"]}</td>'
        table+=f'<td>{p["header"]["count"]}</td><td>{p["values"]:,}</td>'
        table+=''.join(f'<td>{t["time"][k]["wall"]:.3f}</td>' for k in 'AB')
        table+=cell(t['delta']['wall'])+cell(t['delta']['interval'])
        table+=f'<td>{p["conv"]:.6f}</td><td>{p["held"]:.6f}</td></tr>'
    totals=header('2組合計','A 実時間','B 実時間','実時間差','A 最終区間','B 最終区間','最終区間差')
    for n in ('3','4'):
        totals+=f'<tr><td>{n}人</td>'
        for field in ('wall','interval'):
            a,b=[sum(data[n+i]['time'][k][field] for i in 'ab') for k in 'AB']
            totals+=f'<td>{a:.2f}秒</td><td>{b:.2f}秒</td>'+cell(100*(b/a-1))
            print(n,field,a,b,100*(b/a-1))
        totals+='</tr>'
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>3択更新｜対象外の木での変動</title><style>body{{font:15px/1.65 system-ui;color:#173649;padding:16px;margin:auto;max-width:1070px}}a{{color:#15668a}}h1{{font-size:1.5rem}}h2{{font-size:1.17rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:6px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf3f7}}.faster{{color:#00644e}}.slower{{color:#98360f}}</style>
<a href="./">進捗と公開レンジ</a>　<a href="study175.html">8人での部分計測</a>　<a href="study144.html">対照版と従来版の比較</a>
<h1>3択を使わない木でも計測時間はどれだけ変わるか</h1>
<p><strong>対象外の対照試験。</strong> HU設定は単一ベット（3人60%、4人67%）・レイズなし。CheckかBet、またはFoldかCallしかなく、3択更新の効果を測れません。時間差は、他の処理や実行環境でも生じる変動です。</p>
<p>Aは勝敗順＋同時精算、Bはそれに3択の更新だけを追加。到達量の計算は変更せず。実時間はプロセス起動から終了まで、最終区間は最終passの0回から8回の進捗記録まで（途中の評価込み）。緑は短縮、赤は延長。</p>
<div>{totals}</tbody></table></div>
<h2>学習ごとの比較と同値確認</h2>
<p>7組とも、第一passの戦略、全判断×169手の保存戦略、延べ{sum(t['proof']['values'] for t in data.values()):,}個の行動EV、全席の評価、時刻を除く進捗が従来版の記録とも一致。リンク先は同じ結果の保存レンジです。</p>
<div>{table}</tbody></table></div>
<p>各3スレッド。3人は60bb・通常ブラインド・レーキなし、4人は120bb・1/1/1・レーキ5%上限4bb切り上げ。各2組は学習32枚、第一2回＋最終8回。下3行は分類方法を変えた3人の短い同値試験で最終4回。評価16枚、NCはNashConv、単位bb。Heldは分割標本の推定値で負にもなります。</p>
<p>下3行は別ビルドの作業と時間帯が重なったため速度判定から除外。とくにRiverのみの所要時間が倍以上になっています。独立評価で収束の優劣を測ったものではなく、8人の総時間も推定していません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(page(a.root),encoding='utf8')
