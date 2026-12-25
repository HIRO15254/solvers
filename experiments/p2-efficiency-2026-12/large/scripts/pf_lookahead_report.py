"""Display what one more average update buys and where RFI errors do not improve."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ordered_train import load


def page(records,cases):
    clock=[]
    grades=[]
    for c in cases:
        results=[load(records/f'pf-lookahead-{c}-{g}.json') for g in 'ab']
        if len({t['next'] for t in results})!=2 or len({t['binary'] for t in results})!=1:
            raise ValueError('different binary or repeated profile')
        name={'N3':'3人60bb','N4':'4人120bb'}[c]
        for t in results:
            link=f'study145-{c}-{t["learner"]}.html'
            compute,save,actual=map(lambda k:1000*t[k],('compute','save','full'))
            clock.append(f'<tr><td><a href="{link}">{name}・{t["seed"]}</a></td><td>{t["steps"]} → {t["steps"]+1}</td>'
                         f'<td>{compute:.3f}</td><td>{save:.3f}</td><td>{actual:.2f}</td><td>{100*(compute+save)/actual:.2f}%</td>'
                         f'<td>{t["bytes"]:,} byte 一致</td></tr>')
        for mode,label in (('all','現時点'),('following','次の平均PF'),('both','従来の補正')):
            panel=[r for t in results for r in t['paired'][mode]]
            if len(panel)!=4:
                raise ValueError('incomplete panel')
            scores=[mean(x[k] for x in panel) for k in ('conv','held','absolute','signed','bias')]
            scores.extend(mean(x['other'][k] for x in panel) for k in ('absolute','bias'))
            grades.append(f'<tr class="{mode}"><td>{name}・{label}</td>'+''.join(f'<td>{v:.6f}</td>' for v in scores)+'</tr>')
            print(c,label,*[round(v,6) for v in scores])
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>次の平均PFを先に計算する</title><style>body{{font:15px/1.65 system-ui;color:#173649;margin:18px auto;padding:0 14px;max-width:1080px}}h1{{font-size:1.45rem}}h2{{font-size:1.14rem}}a{{color:#185b84}}p{{margin:10px 0}}table{{font-variant-numeric:tabular-nums;border-collapse:collapse;white-space:nowrap;width:100%}}div{{overflow:auto}}th,td{{text-align:right;padding:7px;border-bottom:1px solid #c7d5dc}}td:first-child,th:first-child{{text-align:left}}th{{background:#e8f1f5}}.following{{background:#e6f6ee}}.all{{border-top:2px solid #a1b6c1}}aside{{padding:10px 14px;border-left:4px solid #be8732;background:#fff7e8}}</style>
<a href="./">進捗とLarge</a>　<a href="study131.html">同じ継続先での元の比較</a>
<h1>追加のPostflop学習なしで、次の平均PFを取り出せるか</h1>
<p>PFの平均に加える行動は、前回の終了時に決まっています。現在の戦略と本人の到達率で平均を一度だけ進め、次のボードや利得を見る前に保存。その後、実際に1反復進め、全席・全判断・169手の出力を照合しました。</p>
<div><table><thead><tr><th>レンジの比較</th><th>最終pass</th><th>計算 ms</th><th>保存 ms</th><th>実際の追加 ms</th><th>保存込み比</th><th>追加後のPFと比較</th></tr></thead><tbody>{''.join(clock)}</tbody></table></div>
<p>比は、先取り計算と単独のPF保存に要した時間を、保存を除く通常1回の計算時間で割ったものです。求解全体の倍率ではありません。</p>
<aside>先取りできるのは次の平均PFだけです。Postflop戦略、後悔、3人表や再開用の状態は進みません。これを繰り返して何回分も先に進むことはできません。</aside>
<h2>別学習のPostflop・3人表で採点（bb）</h2>
<div><table><thead><tr><th>条件</th><th>NashConv/人</th><th>Held/人</th><th>固定絶対差</th><th>符号付き</th><th>席別偏り</th><th>別固定絶対差</th><th>別固定偏り</th></tr></thead><tbody>{''.join(grades)}</tbody></table></div>
<p>各木は学習2組と採点ボード2組の平均。現時点でOpenが10〜90%の手と重みを固定し、Open−Foldの差を集計。席別偏りは席内の符号付き平均の絶対値を重み付けした値。別固定はもう一方の学習で対象を選択。従来の補正は現時点からの相殺と配分です。</p>
<p>通常の追加後と同じPFなので、別の継続先で行った既存の採点を再集計しています。独立試行の数は増えていません。平均の逸脱が下がっても、固定した混合手の価格が0に近づくとは限りません。8人の保存解とPFの木は変更していません。</p></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=['N3','N4'])
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf-8')
