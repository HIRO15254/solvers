"""Compare one transformation against three controls without pooling different BB baselines."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ahead_flow import DRAWS,MODES,load


LABELS={'all':'現在の平均','following':'次の平均','both':'従来の補正','ahead':'次の平均＋配分'}
KEYS=('conv','held','absolute','bias','worst')


def breakdown(entries,base):
    outcome={}
    for k in KEYS:
        pairs=[]
        for t in entries:
            a=t['paired']['ahead']
            b=t['paired'][base]
            row=[]
            for x,y in zip(a,b,strict=True):
                if (x['learner'],x['draw'])!=(y['learner'],y['draw']):
                    raise ValueError('not paired')
                row.append(x[k]-y[k])
            if len(row)!=4 or abs(mean(row)-(t['summary']['ahead'][k]-t['summary'][base][k]))>1e-10:
                raise ValueError('wrong panel')
            pairs.append(row)
        wins=lambda values:sum(d<0 for d in values)
        outcome[k]=[wins(mean(pair) for pair in pairs),wins(mean(pair[i:i+2]) for pair in pairs for i in (0,2)),
                    wins(d for pair in pairs for d in pair),mean(mean(pair) for pair in pairs)]
    return outcome


def page(records,cases):
    rows=[load(records/f'ahead-flow-{c}.json') for c in cases]
    n=len(rows)
    parts=[]
    detail=[]
    for base in ('following','all','both'):
        score=breakdown(rows,base)
        print('VERSUS',base,score,flush=True)
        blocks=[]
        for t in rows:
            c=t['case']
            game=t['game']
            name=f'{game["seats"]}人 {game["stack"]}bb・{game["opening"]/game["bb"]:g}x'
            diff=[t['summary']['ahead'][k]-t['summary'][base][k] for k in KEYS]
            cells=''.join(f'<td class="{"good" if x<0 else "bad" if x>0 else ""}">{x:+.6f}</td>' for x in diff)
            link='　'.join(f'<a href="study146-{c}-{g}.html">{g.upper()}</a>' for g in 'ab')
            blocks.append(f'<tr><td>{name}</td>{cells}<td>{link}</td></tr>')
            if base=='following':
                print('TREE',c,' '.join(f'{x:+.6f}'for x in diff))
                for mode in ('all','both','following','ahead'):
                    values=t['summary'][mode]
                    cells=''.join(f'<td>{values[k]:.6f}</td>' for k in ('conv','held','absolute','signed','bias','worst'))
                    detail.append(f'<tr><td>{name}</td><td>{LABELS[mode]}</td>{cells}</tr>')
        for idx,(title,den) in enumerate((('改善した木',n),('改善した学習',n*2),('改善した採点組',n*4))):
            cells=''.join(f'<td>{score[k][idx]} / {den}</td>' for k in KEYS)
            blocks.append(f'<tr class="count"><td>{title}</td>{cells}<td></td></tr>')
        parts.append(f'<section id="{base}"><h2>次の平均＋配分 − {LABELS[base]}</h2><div><table><thead><tr><th>木とOpen</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ固定絶対差</th><th>Δ席別偏り</th><th>Δ最大席</th><th>実レンジ</th></tr></thead><tbody>{"".join(blocks)}</tbody></table></div></section>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>次の平均PFと手の配分</title>
<style>body{{font:15px/1.6 system-ui;color:#163247;margin:20px auto;padding:0 14px;max-width:1070px}}a{{color:#175f88}}h1{{font-size:1.45rem}}h2{{font-size:1.12rem}}p{{margin:8px 0}}table{{font-variant-numeric:tabular-nums;border-collapse:collapse;white-space:nowrap;width:100%}}div{{overflow:auto}}th,td{{text-align:right;padding:6px;border-bottom:1px solid #d6e0e4}}td:first-child,th:first-child{{text-align:left}}th,.count{{background:#ecf3f7}}.count{{font-weight:600}}.good{{color:#00634c}}.bad{{color:#a33b19}}select,summary{{font:inherit;color:#174e69;padding:6px}}summary{{margin-top:12px;cursor:pointer}}section:not(:first-of-type){{display:none}}</style>
<a href="./">進捗とLarge</a>　<a href="study145.html">次回のPFを取り出す仕組み</a>
<h1>次の平均PFで、行動ごとの総量を保ちながらハンドを入れ替える</h1>
<p>各地点で変更前の本人到達率を使い、各行動のコンボ総量を保って配分。総量が同じでも、その後の相手の手や採点価格まで同じとは限りません。緑のマイナスが改善、単位はbb。最大席は各採点で最も逸脱が大きい席です。</p>
<label>比較対象　<select id="control"><option value="following">次の平均（配分の効果だけ）</option><option value="all">現在の平均</option><option value="both">従来の補正（相殺と配分）</option></select></label>
{''.join(parts)}<details><summary>4方式の数値と符号付きの差</summary><div><table><thead><tr><th>木</th><th>方式</th><th>逸脱/人</th><th>Held/人</th><th>固定絶対差</th><th>符号付き</th><th>席別偏り</th><th>最大席</th></tr></thead><tbody>{''.join(detail)}</tbody></table></div></details>
<p>各木で別学習の継続先を1つ固定し、同じ別学習でOpen 10〜90%の手と重みを決めています。符号付きはOpen−Fold、席別偏りは各席で平均した後に絶対値を取ったもの。逸脱はPF NashConv/人、Heldはボードを二分した別標本での逸脱推定です。</p>
<p>4人150bbは別学習で条件を満たす手がCOの3クラスだけで、BTNは0クラスです。BTNの誤差を0とはせず、固定手の集計対象から外しています。逸脱とHeldは全席です。</p>
<p>学習2組 × 新しい採点ボード2組。4組は独立な4学習ではありません。3人は24枚、4人は48枚。60bbはレーキなし、80・120・150bbは1/1/1。実レンジのA・Bは学習の違い。8人Largeの入力と解は変更していません。</p>
<script>const selector=document.querySelector('#control');function change(){{for(const panel of document.querySelectorAll('section'))panel.style.display=panel.id===selector.value?'block':'none'}}selector.addEventListener('change',change);change();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf-8')
