"""Show positive and negative action coverage beside end-to-end release measurements."""
from argparse import ArgumentParser
from pathlib import Path

from release_packed_report import LABELS,cell,header,load
from triple_transfer import KEYS


def render(root):
    runs={key:load(root/f'triple-transfer-{key}.json') for key in KEYS}
    shape=header('条件','PF判断','HU地点','3択あり','Flop 3択','Turn 3択','River 3択','3択 / 全判断','旧試験の3択')
    total=header('2組合計','A 秒','B 秒','実時間差','A 最終区間','B 最終区間','区間差')
    trial=header('実レンジ・EV','順序','行動EV数','A 秒','B 秒','実時間差','区間差','NC/席','Held/席')
    for n in ('3','4'):
        a,b=[runs[n+k] for k in 'ab']
        cov=a['coverage']
        q=cov['positive']['shape']
        if (a['trace']!=b['trace'] or q!=b['coverage']['positive']['shape'] or
                a['order']!=b['order'][::-1] or a['binaries']!=b['binaries']):
            raise ValueError('mismatched comparison group')
        label=n+'人'+('60bb' if n=='3' else '120bb')
        hits=sum(q['triples'])
        count=sum(q['arity'].values())
        shape+=f'<tr><td>{label}</td><td>{q["pf"]}</td><td>{q["sites"]}</td><td>{q["with_three"]}</td>'
        shape+=''.join(f'<td>{v:,}</td>' for v in q['triples'])
        shape+=f'<td>{hits:,} / {count:,}（{hits/count:.1%}）</td><td>{sum(cov["negative"]["shape"]["triples"])}</td></tr>'
        total+=f'<tr><td>{label}</td>'
        for field in ('wall','interval'):
            x,y=[sum(r['time'][k][field] for r in (a,b)) for k in 'AB']
            total+=f'<td>{x:.3f}</td><td>{y:.3f}</td>'+cell(100*(y/x-1))
            print(label,field,x,y,100*(y/x-1))
        total+='</tr>'
    for k,r in runs.items():
        p=r['proof']
        trial+=f'<tr><td><a href="study177-{k}.html">{LABELS[k]}</a></td><td>{r["order"]}</td><td>{p["values"]:,}</td>'
        trial+=''.join(f'<td>{r["time"][v]["wall"]:.3f}</td>' for v in 'AB')
        trial+=cell(r['delta']['wall'])+cell(r['delta']['interval'])
        trial+=f'<td>{p["conv"]:.6f}</td><td>{p["held"]:.6f}</td></tr>'
    def table(rows):
        return '<div>'+rows+'</tbody></table></div>'
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>3択処理の実求解比較</title><style>body{{font:15px/1.58 system-ui;color:#173649;padding:16px;margin:auto;max-width:1060px}}a{{color:#15668a}}h1{{font-size:1.55rem}}h2{{font-size:1.17rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:6px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf3f7}}.faster{{color:#00644e}}.slower{{color:#98360f}}</style>
<a href="./">進捗</a>　<a href="solution-large.html">8人の公開レンジ</a>　<a href="study175.html">8人HU部分計測</a>　<a href="study176.html">3択がない対照</a>
<h1>3択がある木で、求解全体にどれだけ効くか</h1>
<p>Aは勝敗順＋同時精算、Bは3択の更新もまとめた版。計測用のコードは入れず、各3スレッド。実時間は起動から終了まで、最終区間は最終passの0回から4回の進捗記録まで（評価込み）。負は短縮、正は延長。</p>
{table(total)}
<h2>本当に3択があるか</h2>
<p>3人・4人のPFを保ったままHUだけ8人と同じ50%・All-in、最初のレイズは50%・100%・All-inに変更。別ビルドで両方の木の更新経路に入ったことと出力一致を確認。下の表は更新回数でなく木の判断数です。</p>
{table(shape)}
<h2>同じ入力の保存解を照合</h2>
<p>第一pass戦略、最終PFの全169手、延べ{sum(r['proof']['values'] for r in runs.values()):,}件の行動EV、時間を除く進捗と最終評価は各組で一致。全リンクはBの出力です。</p>
{table(trial)}
<p>3人は2.5bb Open・レーキなし、4人は3bb Open・1/1/1・5%上限4bb切り上げ。各2組で3人表のseedと計測順を変更。4分位・学習4枚、第一2回＋最終4回、評価8枚。NCはNashConv、単位bb。短い同値試験で、実戦で使える収束レンジではありません。8人全体の時間や独立評価での改善率には換算できません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(render(a.records),encoding='utf8')
