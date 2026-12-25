"""Static screening report for additional simplifications after the IP overcall restriction."""
from html import escape
from id_persistence import checksum, load
from seat_capacity import STUDY, RECORDS


def render():
    cap = load(RECORDS/'rare-capacity.json')
    assert cap['approved']==checksum(STUDY/'public/large-approved.toml')==checksum(RECORDS/'large-approved.toml')
    lines = load(RECORDS/'rare-lines.json')
    six = load(RECORDS/'compact-six.json')
    assert six['source']==cap['approved']
    assert six['config']==checksum(STUDY/'public/large-6max.toml')==checksum(RECORDS/'large-6max.toml')
    sizes = ''.join(f'<tr><td>{t} スレッド</td><td>{r["bytes"]/2**30:.2f} GiB</td>'
                    f'<td>{"上限内" if r["bytes"]<=25.6*2**30 else "上限超過"}</td></tr>'
                    for t,r in six['resources'].items())
    stats = lines['profiles']
    cases = cap['cases']
    base = cases['base']
    rows = []
    for tag in ['five_multi','five','sq_cold','sb_sq_cold','bb_double','sb_over','bb_over',
                'over3','over4','flatter_4','ip_sq','ip_cold','sb_cold','bb_cold']:
        r = cases[tag]
        a,b = (stats[k][tag] for k in ['public','standard'])
        assert a['actions']==b['actions']
        row = [r['label'],*[f'{t["frequency"]*10000:.2f} ± {t["se"]*10000:.2f}' for t in [a,b]],
               f'{base["nodes"]-r["nodes"]:,}',f'{r["gib"]["24"]:.2f}',f'{r["gib"]["32"]:.2f}',
               *[f'{t["opportunity"]*100:.4f}' for t in [a,b]]]
        rows.append('<tr>'+''.join(f'<td>{escape(cell)}</td>' for cell in row)+'</tr>')
    assert len(rows)==len(cases)-1
    five = cases['five_multi']
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Large｜6-max・IP Overcall禁止</title><style>
body{{background:#101923;color:#e1e9f3;font:15px/1.7 system-ui,sans-serif;margin:1.5rem auto;max-width:1140px;padding:0 14px 3rem}}a{{color:#8ddaff;margin-right:1em}}h1{{font-size:1.5rem}}h2{{font-size:1.15rem;margin-top:1.5rem}}strong{{color:#70e8c4}}th,small,.note{{color:#afc1d4}}table{{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%;font-size:14px}}td,th{{padding:.42em .56em;border-bottom:1px solid #364758;white-space:nowrap;text-align:right}}td:first-child,th:first-child{{text-align:left}}.scroll{{overflow:auto}}tbody tr:first-child{{background:#193740}}p{{margin:.6em 0}}li{{margin:.48em 0}}
</style><nav><a href="index.html">進捗</a><a href="cold-call.html">変更前のCall比較</a><a href="solution-large.html">旧8人解</a></nav>
<h1>次回Large：6-max・IP Overcall禁止</h1>
<p><strong>入力確定・未求解</strong>　150点、SB 1 / BB 1 / BB Ante 1、Open 3。フロップが開けばチェック回しも含めて5%を1点単位で切り上げ、上限4点。刻み5betとPostflopの選択肢は維持。</p>
<p><a href="large-6max.toml" download>6人版の入力を取得（{six['threads']}スレッド）</a>{base['nodes']:,} → {six['menus']['nodes']:,}ノード。32 GiB機では16スレッドで推定23.87 GiB。</p>
<p>6人版のUTGは8人版のLJに相当。HJ・CO・BTN・SB・BBは同じです。8人版の最初の2人がFoldした後と、全{six['menus']['decisions']:,}判断の手番と選択肢が一致しました。先に降りた2人によるカードの偏りは6人版では生じないので、戦略は同一とは限りません。</p>
<p>例：UTG 3 → HJ CallならCOとBTNはFoldか15へのSqueeze。両者FoldならSBはCallも可能。UTG 3 → HJ 12 → BTN 27ならUTGには54とオールインの両方が残ります。</p>
<details><summary>6人版のメモリ見積もり（自動上限は32 GiBの80%＝25.6 GiB）</summary>
<table><thead><tr><th>並列数</th><th>事前見積もり</th><th>32 GiB機</th></tr></thead><tbody>{sizes}</tbody></table>
<small>実測ピークではありません。20スレッドは25.64 GiBでわずかに超過します。</small></details>
<h2>比較用に残した8人版：IPのOvercallだけを禁止</h2>
<p><strong>確定した変更</strong>　3点Openに1人がCallした後、LJ・HJ・CO・BTNはFoldかSqueeze。最初のCall、SB・BBの判断、3bet以降とPostflopは従来通り。Smallの行動は変更なし。</p>
<p><a href="large-approved.toml" download>承認済みの8人入力を取得（24スレッド）</a>52,350 → {base['nodes']:,}ノード。24スレッドで{base['gib']['24']:.2f} GiB、32スレッドで{base['gib']['32']:.2f} GiBの見積もり。</p>
<h2>8人版での追加削減案は不採用：刻み5betは残す</h2>
<p>旧8人解では該当局面に到達して5betを選んだ場合、刻みの割合は公開版43.5%、標準版38.4%。全配札での出現頻度だけでは削除できません。以下は8人版での比較であり、6人版の戦略ではありません。</p>
<p>例：UTG 3 → HJ 12 → BTN 27 → UTG。現行の54とオールインのうち、54だけを外す案。Fold・Call・オールインと、残り2人での5betは変えません。該当する{stats['public']['five_multi']['actions']}手番でオールインが元からあることを照合しました。</p>
<p>この案だけを加えると{five['nodes']:,}ノード。28スレッドで{five['gib']['28']:.2f} GiB、32スレッドでは{five['gib']['32']:.2f} GiB。64 GiB機の自動上限の目安は51.2 GiBです。実際の速度や再均衡後の精度は未測定です。</p>
<h2>候補を1つずつ足した場合</h2>
<p class="note">回数は旧解の全配札1万回あたり、±は標準誤差1個分。「有利分」はその選択肢のEVが他の全選択肢を上回る分を、その手で判断が回る確率で加重した値（bb/100配札）。小さいほど直接失う選択肢の価値が小さい目安です。</p>
<div class="scroll"><table><thead><tr><th>外す選択肢（非AI＝非オールイン）</th><th>公開 回数</th><th>標準 回数</th><th>減るノード</th><th>24T GiB</th><th>32T GiB</th><th>公開 有利分</th><th>標準 有利分</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<h2>低頻度だけで決めない理由</h2><ul>
<li>2人Call後のBBは、元から3人目のCallができません。スクイーズを禁止すると、AAでもFoldしか残りません。</li>
<li>IPスクイーズへのCold 4betも初参加者のCallが既に禁止されています。4betを消すと、残る初参加者は強制Foldです。</li>
<li>4betへの2人目のCallは公開版ではごく稀ですが標準版では増えます。片方の低頻度はもう一方で再現しません。</li></ul>
<small>既存の各1,000回解を{lines['blocks']*lines['per_block']:,}配札ずつ再生。物理カード16枚を重複なしに配り、各人の手札を維持して行動を抽選。候補地点では行動確率そのものを集計します。既に禁止したIP Overcallが選ばれた時点でその配札の追跡を止め、別行動に振り替えません。評価値は変更前の後続戦略に固定。±には学習・EV推定の誤差は含みません。各案には重複があり、合計できません。資源は別入力での事前見積もりで、元の1,000回解は再計算していません。</small></html>'''


if __name__=='__main__':
    (STUDY/'public/rare-lines.html').write_text(render(),encoding='utf8')
