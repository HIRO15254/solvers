"""Show estimated elapsed ratios and the actual distribution of HU work."""
from argparse import ArgumentParser
from pathlib import Path

from size_sample import DRAWS,estimate,load,times
from used_rows_report import header,cell


def page(records):
    r=load(records/'size-sample.json')
    bins=r['bins']
    rows=r['samples']
    if (r['weighted']!=estimate(bins,rows) or sum(b['sites'] for b in bins)!=2697 or
            abs(sum(b['share'] for b in bins)-1)>1e-10):
        raise ValueError('unmatched aggregate')
    table=header('ノード数','全地点','抽出地点（番号）','推定時間の割合','従来 ms/地点','併用 ms/地点','時間差')
    details=header('地点','ノード','分類','同時精算',*map(str,DRAWS),'時間差')
    for b in bins:
        t=b['timing']
        n=b['sites']
        ids='・'.join(str(z) for _,z in b['selected'])
        table+=f'<tr><td>{b["cap"]//2+1}〜{b["cap"]}</td><td>{n:,}</td><td>{ids}</td><td>{b["share"]:.1%}</td>'
        table+=f'<td>{t["base_ns"]/1e6/n:.2f}</td><td>{t["reuse_ns"]/1e6/n:.2f}</td>'+cell(t['delta'])+'</tr>'
        for nodes,z in b['selected']:
            pair=[x for x in rows if x['z']==z]
            scans,calls=[sum(x['hits'][i] for x in pair) for i in (0,1)]
            details+=f'<tr><td>{z}</td><td>{nodes:,}</td><td>{scans:,}</td><td>{calls:,}</td>'
            details+=''.join(cell(times([x for x in pair if x['seed']==k])['delta']) for k in DRAWS)+cell(times(pair)['delta'])+'</tr>'
    check=header('地点の選択','配り 14301','配り 14302','両方')
    for i,group in enumerate(r['split']):
        check+=f'<tr><td>各区分の{i+1}地点目</td>'+''.join(cell(t['delta']) for t in [*group,r['panels'][i]])+'</tr>'
    check+='<tr><td>全抽出地点</td>'+''.join(cell(t['delta']) for t in [*r['draws'],r['weighted']])+'</tr>'
    overlap='、'.join(map(str,r['overlap'])) or 'なし'
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Large の規模別走査</title>
<style>body{{font:15px/1.6 system-ui;color:#173649;padding:16px;margin:auto;max-width:1010px}}a{{color:#15668a}}h1{{font-size:1.5rem}}h2{{font-size:1.17rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:5px 7px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf3f7}}.faster{{color:#00644e}}.slower{{color:#98360f}}p{{margin:8px 0}}</style>
<a href="./">進捗とLarge</a>　<a href="study136.html">最初の8地点</a>　<a href="study137.html">別の木での実求解</a>
<h1>Largeの2,697地点を規模別に数えて推定したHU走査時間の変化：{r['weighted']['delta']:+.2f}%</h1>
<p>元の8人の木で、勝敗順とFold・Call同時精算の併用を従来方式と比較。規模別に抽出した{r['sites']}地点×32枚の配り2組で、両席の根の値・後悔と平均への加算が一致。{r['quicker']}/{len(rows)}組で短縮しました。元の8地点と重複した番号：{overlap}。</p>
<p>全地点を実測したわけではありません。各地点を同じ枚数で1回ずつ走査するときの推定で、地点の到達頻度は重みにしていません。カード準備・PF処理・採点・保存や並列処理の待ち時間を含まないため、求解全体の短縮率とは異なります。</p>
<h2>ノード数で区分し、各区分の平均時間に実際の地点数を掛ける</h2>
<div>{table}</tbody></table></div>
<h2>抽出した地点と配りを半分ずつ使った場合</h2><div>{check}</tbody></table></div>
<p>地点は区分内で固定した順序から最大2つ選びました。1地点だけの区分は両方で共用します。実測を単純合算すると{r['raw']['delta']:+.2f}%、区分ごとにノード数で補正すると{r['nodes']['delta']:+.2f}%です。</p>
<h2>抽出した地点ごとの測定</h2><div>{details}</tbody></table></div>
<p>同じ1,000回のPFからHUを1回予熱。配りごとに順番を逆にして各方式2回計測。分類と同時精算の件数は各配り1回の合計です。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(page(a.records),encoding='utf-8')
