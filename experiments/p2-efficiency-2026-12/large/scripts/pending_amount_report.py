"""Display independent grades using four comparable response budgets at the same next PF."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from pending_amount import SEEDS,LABELS,load,checksum
from rebank_report import NAMES,delta


LABEL={'residual':'重複を引く','full':'全量を加える','zero':'本人到達ゼロのみ','ahead':'応答補正なし','following':'次の平均のみ','all':'現在の平均'}


def page(records,cases):
    data=[]
    plans=[]
    for c in cases:
        ref=records/f'rebank-{c}.json'
        base=load(ref)['samples']
        for key in LABELS:
            grades=load(records/f'pending-amount-{c}-{key}.json')
            anchor=records/f'pending-grade-{c}-{key}.json'
            if grades['control']!=checksum(anchor) or load(anchor)['source']!=checksum(ref):
                raise ValueError('changed benchmark')
            d={**base[key],**grades['samples'],'residual':load(anchor)['samples']}
            name=NAMES[c]+('・元' if key=='old' else '・新')
            matrix={}
            for method in ('residual','full','zero','ahead'):
                matrix[method]={}
                for against in LABEL:
                    panel={'ahead':d[method],'ref':d[against]}
                    old,new=[delta(panel,'ref',h) for h in LABELS]
                    vals=[*old[:2],*old[2:4],*new[2:4],old[4],new[4]]
                    matrix[method][against]=[[mean(x),sum(v<0 for v in x)] for x in vals]
                    if (method,against) in [('residual','full'),('zero','ahead'),('full','following'),('full','all')]:
                        print(c,key,method,against,*[f'{mean(x):+.7f}({sum(v<0 for v in x)})' for x in vals[:6]])
            data.append(dict(name=name,matrix=matrix))
        for learner,t in zip('ab',grades['training'],strict=True):
            if t['residual']['max_diff']>1e-10:
                raise ValueError('different controls')
            cells=''.join(f'<td>{t[m]["retained"]:.4f}</td>' for m in ('residual','full','zero'))
            plans.append(f'<tr><td><a href="study149-{c}-{learner}.html">{NAMES[c]}・学習{learner.upper()}</a></td><td>{t["zero"]["eligible"]} / {t["full"]["eligible"]}</td>{cells}</tr>')
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>応答補正の量と適用先</title><style>
body{{font:15px/1.6 system-ui;max-width:1100px;margin:18px auto;padding:0 12px;color:#18394b}}a{{color:#165a80}}h1{{font-size:1.4rem}}h2{{font-size:1.15rem}}select{{font:inherit;padding:4px}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}}th,td{{padding:6px 4px;text-align:right;border-bottom:1px solid #d4e0e6}}th:first-child,td:first-child{{text-align:left}}th{{background:#ebf3f6}}small{{color:#586e79}}.good{{color:#00634c}}.bad{{color:#a33b19}}.sum{{font-weight:600;background:#eef6f5}}</style>
<a href="./">進捗とLarge</a>　<a href="study148.html">先取りと応答の統合</a>　<a href="study147.html">採点元と固定手</a>
<h1>先取りに応答の補正をどこまで加えるか</h1>
<p>先取りした平均と最後の配分は共通。応答の交換に使う重みだけを変更。「重複を引く」は次の平均に加算済みの分を差し引き、「全量を加える」は差し引きません。「本人到達ゼロのみ」は現在の戦略で本人が選ばない経路だけを対象にします。</p>
<label>候補 <select id="method"></select></label>　−　<label>比較対象 <select id="against"></select></label>
<div><table><thead><tr><th>条件と継続先</th><th>Δ逸脱/人</th><th>ΔHeld/人</th><th>元・絶対差</th><th>元・偏り</th><th>新・絶対差</th><th>新・偏り</th></tr></thead><tbody id="results"></tbody></table></div>
<p>単位bb。緑は減少、小さい数字は2学習×2採点組のうち改善した数です。元・新は別々に学習した継続先と、そこで選んだ固定混合手。偏りは席ごとにOpen−Foldの平均を取った後、その絶対値を集計します。</p>
<h2>応答の交換で移動した量（延べコンボ）</h2>
<div><table><thead><tr><th>実レンジ</th><th>到達ゼロ / 対象手</th><th>重複を引く</th><th>全量を加える</th><th>本人到達ゼロのみ</th></tr></thead><tbody>{''.join(plans)}</tbody></table></div>
<p>対象手は各判断と手の組み合わせ。量は先取りした平均での本人到達率とコンボ数で重み付けした値で、補正後の配分や相手の到達率を含みません。8人の木・保存解は変更していません。</p>
<script>const data={json.dumps(data,separators=(',',':'),ensure_ascii=False,allow_nan=False)},names={json.dumps(LABEL,ensure_ascii=False)};
const m=document.querySelector('#method'),b=document.querySelector('#against');for(const k of Object.keys(names)){{if(k in data[0].matrix)m.add(new Option(names[k],k));b.add(new Option(names[k],k))}}b.value='full';
function refresh(){{if(m.value===b.value)b.value=m.value==='residual'?'full':'residual';for(const opt of b.options)opt.disabled=opt.value===m.value;
const wins=Array(6).fill(0);let out='';for(const row of data){{let vals=row.matrix[m.value][b.value];out+='<tr><td>'+row.name+'</td>';vals.slice(0,6).forEach(([x,w],i)=>{{wins[i]+=w;out+='<td class="'+(x<0?'good':x>0?'bad':'')+'">'+(x>0?'+':'')+x.toFixed(7)+' <small>'+w+'/4</small></td>'}});out+='</tr>'}}
document.getElementById('results').innerHTML=out+'<tr class="sum"><td>改善した比較</td>'+wins.map(w=>'<td>'+w+' / '+data.length*4+'</td>').join('')+'</tr>'}}
m.onchange=refresh;b.onchange=refresh;refresh();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    a.out.write_text(page(a.records,a.cases),encoding='utf-8')
