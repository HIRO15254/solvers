"""Display wall time and training components, retaining the cost of both first passes."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from long_report import LABELS
from paired_pool import CASES,FIELDS,KINDS,checksum,load


METHODS=('単独A','単独B','実現量平均','対数平均')


def summarize(records,c):
    cross=records/f'long-cross-{c}.json'
    inputs=records/f'paired-pool-{c}.json'
    report=load(records/f'paired-score-{c}.json')
    if report['ref']!=checksum(cross) or report['input']!=checksum(inputs):
        raise ValueError('changed reference')
    source=load(cross)['matrix']['240']['240']
    training=load(inputs)
    points=[]
    for t in training:
        depth=t['steps']
        raw=source[str(depth-1)]['following']
        costs=[w+s for w,s in zip(t['prefix'],t['train'],strict=True)]
        for i,method in enumerate(METHODS):
            if i<2:
                rows=[r for r in raw if r['learner']==i]
                wall,core=t['wall'][i],costs[i]
            else:
                k=KINDS[i-2]
                rows=report['paired'][f'{depth}-{k}']
                wall,core=sum(t['wall'])+t['costs'][k],sum(costs)+t['costs'][k]
            if [v['draw'] for v in rows]!=[v['draw'] for v in raw[:2]]:
                raise ValueError('different pricing samples')
            points.append((depth,method,wall,core,[mean(x[f] for x in rows) for f in FIELDS]))
    if max(v[2] for v in points[:4])>min(v[2] for v in points[4:6]) or max(v[3] for v in points[:4])>min(v[3] for v in points[4:6]):
        raise ValueError('short-run pair exceeded budget')
    return points


def build(records,cases):
    sections=[]
    for c in cases:
        points=summarize(records,c)
        sections.append(f'<h2><a href="study156-{c}.html">{LABELS[c]}・8戦略のレンジ</a></h2>')
        tables=[]
        for key,indices in [('value',None),('long',[4,5]),('short',[0,1])]:
            ref=[mean(points[i][4][j] for i in indices) for j in range(5)] if indices else [0.]*5
            rows=[]
            for i,(depth,method,wall,core,values) in enumerate(points):
                y=[a-b for a,b in zip(values,ref,strict=True)]
                if i in (2,3,6,7) and indices:
                    print('POOL_VS',c,key,depth,method,round(wall,4),round(core,4),*[round(v,6) for v in y])
                cells=''.join(f'<td class="{"" if not indices or j==4 else "good" if v<0 else "bad" if v>0 else ""}">{v:+.6f}</td>' for j,v in enumerate(y))
                mode='over' if i>=6 else 'pair' if i>=2 and i<4 else ''
                rows.append(f'<tr class="{mode}"><td>{depth}回・{method}</td><td>{wall:.2f}</td><td>{core:.2f}</td>{cells}</tr>')
            tables.append(f'<tbody data-mode="{key}"'+(' hidden' if indices else '')+'>'+''.join(rows)+'</tbody>')
        sections.append('<div><table><thead><tr><th>方式</th><th>全体秒</th><th>学習等の秒</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>偏り</th><th>Open−Fold</th></tr></thead>'+''.join(tables)+'</table></div>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>短い2本か長い1本か</title><style>
body{{font:15px/1.5 system-ui;max-width:1180px;margin:16px auto;padding:0 12px;color:#163b50}}a{{color:#155477}}h1{{font-size:1.35rem}}h2{{font-size:1.04rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}}th,td{{padding:5px 4px;text-align:right;border-bottom:1px solid #d9e3e9}}th:first-child,td:first-child{{text-align:left}}th{{background:#eaf2f7}}.pair{{background:#eaf8f0}}.over{{background:#fff2e8}}.good{{color:#00634c}}.bad{{color:#a33b19}}</style>
<a href="./">進捗とLarge</a>　<a href="study152.html">独立採点の条件</a>
<h1>短い学習2本を合成するか、1本を長く回すか</h1>
<p>緑の行は241回の単独学習より短い時間で完了する2本の合成、橙の行は約2倍の時間が必要な参考値です。金額や経過時間の予測ではなく、同じ3スレッドで別々に測った時間の合計です。</p>
<label>精度の表示 <select id="mode"><option value="value">実測値</option><option value="long">単独241回の2学習平均との差</option><option value="short">単独81回の2学習平均との差</option></select></label>
{''.join(sections)}
<p>2本のPFを手番ごとに本人到達で重み付けして合成。実現量平均は確率、対数平均は確率の対数を平均して正規化します。比較の基準は個別に採点した2学習の成績の平均です。3人の2条件で各1ペア、8人に適用していません。</p>
<p>全体秒は保存・評価込み、学習等の秒は両段階の学習時間です。合成時はどちらにも変換時間を含めます。独立の240回学習でHUと固定手を揃え、同一24ボード×2組でPFを採点。単位はbb。差の表示では減少が緑です。Heldは負になることがあります。</p>
<script>const m=document.getElementById('mode');m.onchange=()=>{{for(const x of document.querySelectorAll('tbody'))x.hidden=x.dataset.mode!==m.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    a.out.write_text(build(a.records,a.cases),encoding='utf-8')
