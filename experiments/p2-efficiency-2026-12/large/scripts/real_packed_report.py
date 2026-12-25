"""Show all pairs for the prior trained three-seat approach on the Large tree."""
from argparse import ArgumentParser
from pathlib import Path

from ordered_train import load
from real_sibling import times
from used_rows_report import header,cell


def sensitivity(previous,current):
    table=header('方式','ボード','全地点合計','各地点を等重み','1地点を除いても短縮','1地点を除いた増減幅')
    for title,data in [('分位再利用',previous),('勝敗順＋同時精算',current)]:
        for seed in sorted({x['seed'] for x in data}):
            subs=[x for x in data if x['seed']==seed]
            if len({x['z'] for x in subs})!=8 or len(subs)!=8:
                raise ValueError('expected the same eight locations')
            equal=sum(times([x])['delta'] for x in subs)/len(subs)
            deltas=[times([x for x in subs if x['z']!=drop['z']])['delta'] for drop in subs]
            low,high=min(deltas),max(deltas)
            negatives=sum(v<0 for v in deltas)
            table+=f'<tr><td>{title}</td><td>{seed}</td>'+cell(times(subs)['delta'])+cell(equal)
            table+=f'<td>{negatives}/8</td><td>{low:+.2f}% 〜 {high:+.2f}%</td></tr>'
    return table+'</tbody></table>'
def panel(records):
    r=load(records/'real-packed.json')
    prev=load(records/'real-sibling.json')
    locations=sorted({(x['nodes'],x['z']) for x in prev['samples']},reverse=True)
    if len(locations)!=8 or prev['source']!=r['source']:
        raise ValueError('different inputs')
    tables=[]
    for n,first in [(32,13601),(8,13301)]:
        group=[x for x in r['samples'] if x['count']==n]
        t=r['counts'][str(n)]
        if len(group)!=16 or any(t[k]!=v for k,v in times(group).items()):
            raise ValueError('unmatched timing')
        title=f'<h2>{n}枚・短縮 {t["faster"]}/16組</h2>'
        table=header('地点','ノード数','分類','同時精算','通常 ms','併用 ms',str(first),str(first+1),'合計')
        for nodes,z in [*locations,(None,None)]:
            rows=[x for x in group if z is None or x['z']==z]
            shots=[[x for x in rows if x['seed']==seed] for seed in (first,first+1)]
            if any(len(s)!=(8 if z is None else 1) for s in shots):
                raise ValueError('missing draw')
            scans,pairs=[sum(x['hits'][k] for x in rows) for k in (0,1)]
            a=times(rows)
            table+=f'<tr><td>{z if z is not None else "合計"}</td><td>{nodes or ""}</td><td>{scans:,}</td><td>{pairs:,}</td>'
            table+=f'<td>{a["base_ns"]/1e6:.2f}</td><td>{a["reuse_ns"]/1e6:.2f}</td>'
            table+=''.join(cell(times(s)['delta']) for s in [*shots,rows])+'</tr>'
        tables.append(title+'<div>'+table+'</tbody></table></div>')
        print(n,t,flush=True)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>3人の計測からLargeへの移植</title>
<style>body{{font:15px/1.6 system-ui;color:#173649;padding:16px;margin:auto;max-width:1100px}}a{{color:#15668a}}h1{{font-size:1.5rem}}h2{{font-size:1.17rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:5px 7px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th,tr:last-child{{background:#ebf3f7;font-weight:600}}.faster{{color:#00644e}}.slower{{color:#98360f}}p{{margin:8px 0}}</style>
<a href="./">進捗と実レンジ</a>　<a href="study133.html">地点番号からPF経路を確認</a>
<h1>カード番号を勝敗順に並べ、相手のFold・Callを一緒に精算</h1>
<p>3人150bb・512回学習した2組の戦略で、HU走査が合計11.364→10.539秒になった方式です。8人の比較には元の1,000回のPFを使用し、HUは各地点で1回予熱。結果を3人と合算していません。</p>
<p>全32組で両席の根の値・後悔と平均への加算が一致。8枚では以前の別ビルドの値とも照合。測定順は1組目が通常→併用→併用→通常、2組目は逆。マイナスが短縮です。分類と同時精算は両組で各1回ずつ走査したときの件数です。</p>
{''.join(tables)}
<h2>大きな地点だけが結果を左右していないか</h2>
<p>各組で8地点から1つずつ除外し、残り7地点の合計時間を比較しました。等重みの列は8地点それぞれの増減率の平均です。比較用に同じ8枚で試した分位再利用も掲載。除外後の8通りは同じ実測の再集計で、独立した8回の実験ではありません。</p>
<div>{sensitivity(prev['samples'],r['samples'])}</div>
<p>計測したのはHUの走査だけです。追加の並べ替え用データは1ボード27,080バイト、32枚で866,560バイト。準備・PF・採点・保存は別で、Large全体の所要時間は推定していません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(panel(a.records),encoding='utf-8')
