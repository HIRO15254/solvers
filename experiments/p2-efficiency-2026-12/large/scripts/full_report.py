"""Independent pricing of the complete adjustment. Count learner means separately for transfer games."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from full_grade import CASES,BASES,DRAWS,FIELDS,difference,load,checksum


LABELS=('通常の追加1回のPF','現在の平均PF','先取りと配分のみ','現在の平均に応答補正と配分')


def collect(records,cases):
    rows=[]
    time=[]
    for c in cases:
        ref=records/f'ahead-flow-{c}.json'
        old=load(ref)
        g=old['game']
        name=f"{g['seats']}人 {g['stack']}bb {g['opening']/g['bb']:g}x"+(' Ante' if g['ante'] else '')
        r=load(records/f'full-grade-{c}.json')
        if checksum(ref)!=r['reference']:
            raise ValueError('different grades')
        for k in BASES:
            if difference(r['samples'],old['paired'][k])!=r['deltas'][k]:
                raise ValueError('incorrect differences')
        for i,x in enumerate('ab'):
            file=records/f'full-next-{c}-{x}.json'
            t=load(file)
            if checksum(file)!=r['training'][i] or t['check']['worst']>1e-10:
                raise ValueError('different profile')
            point={k:[mean(r['deltas'][k][f][2*i:2*i+2]) for f in FIELDS] for k in BASES}
            if any(sample['learner']!=i for sample in r['samples'][2*i:2*i+2]):
                raise ValueError('unordered learners')
            rows.append((c,x,name,t,point))
            time.append(t['ratio'])
    print('SAVED_RATIO',min(time),max(time),'MAX_ERROR',max(t['check']['worst'] for _,_,_,t,_ in rows))
    return rows


def section(rows,k):
    out=[]
    for transfer in (True,False):
        part=[(c,x,name,t,p[k]) for c,x,name,t,p in rows if (c not in CASES)==transfer]
        if not part:
            continue
        total=len(part)
        wins=[sum(p[i]<0 for *_,p in part) for i in range(4)]
        print('TRANSFER' if transfer else 'REFERENCE',k,total,wins)
        label='別の木での検証' if transfer else '方式の選択に使った木'
        out.append(f'<tr class="group"><td>{label}</td>'+''.join(f'<td>{v}/{total}</td>' for v in wins)+'<td colspan="2"></td></tr>')
        for c,x,name,t,point in part:
            if k in ('following','all'):
                print(k,c,x,' '.join(f'{v:+.6f}' for v in point))
            cells=''.join(f'<td class="{"good" if v<0 else "bad" if v>0 else ""}">{v:+.6f}</td>' for v in point[:4])
            out.append(f'<tr><td><a href="study150-{c}-{x}.html">{name}・{x.upper()}</a></td>{cells}<td>{point[4]:+.6f}</td><td>{t["ratio"]:.2%}</td></tr>')
    return '<tbody id="'+k+'"'+(' hidden' if k!=BASES[0] else '')+'>'+''.join(out)+'</tbody>'


def split(records,cases):
    rows=[]
    for c in cases:
        ref=load(records/f'ahead-flow-{c}.json')
        g=ref['game']
        prior=ref['paired']['following']
        now=load(records/f'full-grade-{c}.json')['samples']
        label=f"{g['seats']}人 {g['stack']}bb {g['opening']/g['bb']:g}x"
        for i in range(2):
            for seat,value in prior[0]['seat'].items():
                def pair(samples):
                    hands=[r['seat'][seat] for r in samples if r['learner']==i]
                    return mean(r['absolute'] for r in hands),mean(r['signed'] for r in hands)
                a,s=pair(prior)
                b,t=pair(now)
                positive=(b+t-a-s)/2
                negative=(b-t-a+s)/2
                if min(a-abs(s),b-abs(t)) < -1e-10:
                    raise ValueError('invalid mean gap')
                name={'0':'BTN','1':'SB','3':'CO'}[seat]
                mark=' class="bad"' if b<a and abs(t)>abs(s) else ''
                rows.append(f'<tr{mark}><td>{label}・{"AB"[i]}・{name}</td><td>{len(value["classes"])}</td>'
                            f'<td>{s:+.6f}</td><td>{t:+.6f}</td><td>{positive:+.6f}</td>'
                            f'<td>{negative:+.6f}</td><td>{b-a:+.6f}</td></tr>')
    return ''.join(rows)


def page(records,cases):
    rows=collect(records,cases)
    opts=''.join(f'<option value="{k}">{label}</option>' for k,label in zip(BASES,LABELS,strict=True))
    body=''.join(section(rows,k) for k in BASES)
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>全量の応答補正を他の木に移す</title><style>
body{{font:15px/1.55 system-ui;max-width:1130px;margin:18px auto;padding:0 12px;color:#193b4d}}a{{color:#155477}}h1{{font-size:1.4rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;margin-top:10px}}th,td{{padding:6px 5px;text-align:right;border-bottom:1px solid #dde4e8}}th:first-child,td:first-child{{text-align:left}}th{{background:#e9f2f8}}.good{{color:#00634c}}.bad{{color:#a33b19}}.group{{font-weight:600;background:#edf5f3}}</style>
<a href="./">進捗とLarge</a>　<a href="study149.html">補正量の検討</a>　<a href="study146.html">先取りと配分</a>
<h1>先取りと全量補正を別の木で検証</h1>
<p>次の平均PFに、本人に再び回ったときの応答を加え、行動ごとの総量を保って配分。補正の強さは全条件で同じです。各行は別学習で、2組の共通ボードの差を平均しました。左端から実レンジを開けます。</p>
<label>候補 − <select id="base">{opts}</select></label>
<div><table><thead><tr><th>条件・学習</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>Δ絶対差</th><th>Δ偏り</th><th>ΔOpen−Fold</th><th>費用/1回</th></tr></thead>{body}</table></div>
<p>帯の数字は減少した学習数。差の単位はbb、緑は減少。逸脱はPF NashConv。混合手は独立に学習した戦略から固定。絶対差は手ごと、偏りは席内で平均した後に絶対値を取ります。符号付きの変化は正ならOpen側への移動です。</p>
<p>費用は候補の計算とPF保存に要した時間を、通常の追加1回の時間で割った値。比較対象を変えても分母は同じです。候補は学習を進めず、Postflopも再開用の状態も更新しません。各条件の継続先は共通の別学習です。8人の結果ではありません。</p>
<details><summary>固定した混合手の内訳：絶対差が下がっても偏るのはなぜか（通常の追加1回と比較）</summary>
<p>各手のOpen−Foldが正ならOpen優位、負ならFold優位として大きさを合計します。どちらも固定手全体の重みで割るので、両列の変化の和が絶対差の変化です。赤字は絶対差が下がっても、席内の符号付き平均が0から遠ざかった行。上の比較対象を変更しても、ここは追加1回との比較です。</p>
<div><table><thead><tr><th>条件・学習・席</th><th>クラス</th><th>追加1回の平均</th><th>候補の平均</th><th>ΔOpen優位</th><th>ΔFold優位</th><th>Δ絶対差</th></tr></thead><tbody>{split(records,cases)}</tbody></table></div></details>
<script>const b=document.querySelector('#base');b.onchange=()=>{{for(const e of document.querySelectorAll('tbody[id]'))e.hidden=e.id!==b.value}};</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf-8')
