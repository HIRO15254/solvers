"""Card mass layout against the already packed scan, same boards in both arms."""
from argparse import ArgumentParser
from pathlib import Path

from ordered_train import load
from real_sibling import times
from used_rows_report import header,cell


def page(d):
    ref=load(d/'real-packed.json')
    sample=load(d/'pair-mass.json')
    if (sample['source']!=ref['source'] or len(sample['samples'])!=32 or
            sorted((r['z'],r['seed'],r['digest']) for r in sample['samples'])!=
            sorted((r['z'],r['seed'],r['digest']) for r in ref['samples'])):
        raise ValueError('different saved PF or outputs')
    copies=[sample,load(d/'pair-mass-b.json'),load(d/'pair-mass-c.json')]
    repeat=header('測定','8枚合計','8枚短縮','32枚合計','32枚短縮','32枚・地点8','32枚・地点41296')
    for i,r in enumerate(copies):
        if any(sample[k]!=r[k] for k in ('source','binary')) or any(
                any(a[k]!=b[k] for k in a if k!='ns') for a,b in zip(sample['samples'],r['samples'],strict=True)):
            raise ValueError('different workload or outputs on repeat')
        repeat+=f'<tr><td>{i+1}回目</td>'
        for n in ('8','32'):
            t=r['counts'][n]
            repeat+=cell(t['delta'])+f'<td>{t["faster"]}/16</td>'
        for z in (8,41296):
            repeat+=cell(times([s for s in r['samples'] if s['z']==z and s['count']==32])['delta'])
        repeat+='</tr>'
    for n in (8,32):
        rows=[x for r in copies for x in r['samples'] if x['count']==n]
        print('ALL_VISITS',n,times(rows),'faster',sum(times([x])['delta']<0 for x in rows))
    table=header('ボード','分類回数','従来 ms','隣接 ms','差','短縮組','1地点ずつ除いた範囲')
    by_size=header('地点','ノード','13301','13302','8枚計','13601','13602','32枚計')
    for n in (8,32):
        t=sample['counts'][str(n)]
        low=min(t['omit'].values())
        high=max(t['omit'].values())
        table+=f'<tr><td>{n}枚</td><td>{t["scans"]:,}</td><td>{t["base_ns"]/1e6:.2f}</td><td>{t["reuse_ns"]/1e6:.2f}</td>'
        table+=cell(t['delta'])+f'<td>{t["faster"]}/16</td><td>{low:+.2f}% 〜 {high:+.2f}%</td></tr>'
    places=sorted({(r['nodes'],r['z']) for r in sample['samples']},reverse=True)
    for nodes,z in [*places,(None,None)]:
        by_size+=f'<tr><td>{z if z is not None else "合計"}</td><td>{nodes or ""}</td>'
        for n,seed in [(8,13301),(32,13601)]:
            rows=[r for r in sample['samples'] if (z is None or z==r['z']) and r['count']==n]
            for k in (seed,seed+1,None):
                by_size+=cell(times([r for r in rows if k is None or r['seed']==k])['delta'])
        by_size+='</tr>'
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>8人の同順位集計</title>
<style>body{{font:15px/1.6 system-ui;color:#173649;padding:16px;margin:auto;max-width:1000px}}a{{color:#15668a}}h1{{font-size:1.5rem}}h2{{font-size:1.17rem}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:5px 7px;border-bottom:1px solid #d4dfea}}td:first-child,th:first-child{{text-align:left}}th{{background:#ebf3f7}}.faster{{color:#00644e}}.slower{{color:#98360f}}p{{margin:8px 0}}</style>
<a href="./">進捗と実レンジ</a>　<a href="study136.html">勝敗順と同時精算</a>　<a href="study133.html">地点のPF経路</a>
<h1>8人LargeのHU走査：同じカードの2種類の重みを隣に置く</h1>
<p>いずれも勝敗順と同時精算を使用。従来は自分より弱い手と同順位の手を別々の配列で持ち、新方式は各カードの重みを隣に並べ、加算と初期化を一緒に行います。マイナスが短縮です。</p>
<h2>同じ8地点を3回ずつ測定</h2><div>{repeat}</tbody></table></div>
<p>32枚の初回に時間が増えた2地点も載せました。初回を含め全ての測定を残しています。繰り返しは同じ配りで計算時間を確認するためで、別の学習ではありません。</p>
<h2>初回の時間と地点ごとの影響</h2>
<div>{table}</tbody></table></div><p>8地点×各2組の配り。1地点ずつ除いた範囲は、残り7地点の合計時間の変化率。分類回数は各条件1回分、時間は各方式2回分です。</p>
<h2>2組の配りで実行順を逆にした比較</h2><div>{by_size}</tbody></table></div>
<p>全32組で両席の根の値・後悔・累積戦略の更新が従来と一致。元の1,000回のPFで各地点のHUを1回予熱した短い走査です。8人全体の計算時間ではありません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(page(a.records),encoding='utf-8')
