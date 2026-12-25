"""Keep new transfer cases separate from the earlier selection panel."""
from argparse import ArgumentParser
from dataclasses import asdict
import json
from pathlib import Path

from holdout_transfer import CASES
from joint_export import PATHS
from ordered_report import validate
from ordered_train import load
from pure_horizon import comparison


def collect(records):
    earlier=load(records/'joint-export-B.json')
    result=[]
    for c,(game,steps,first,_,n,start,draw) in CASES.items():
        r=load(records/f'holdout-transfer-{c}.json')
        validate(r,draw)
        b=r['bank']
        if (r['game']!=asdict(game) or r['case']!=c or b['seed']!=start+20 or b['eval_boards']!=n or
                b['eval_seed']!=draw or b['binary']!=earlier['bank']['binary'] or r['bank_settings']['first']!=first or
                [t['profiles'][m] for t in r['training'] for m in PATHS]!=b['profiles'] or
                r['fail']!={m:comparison(r,m,'both') for m in ('all','following')}):
            raise ValueError('different transfer protocol')
        for i,t in enumerate(r['training']):
            if (t['binary']!=earlier['training'][0]['binary'] or t['seed']!=start+i*10 or t['steps']!=steps or
                    max(t[k] for k in ('mass_error','combined_error','adjusted_error'))>1e-10):
                raise ValueError('different correction or training')
        rows=r['paired']
        for m in ('all','following'):
            def wins(k,other=False):
                return sum(a['other'][k]<v['other'][k] if other else a[k]<v[k]
                           for a,v in zip(rows['both'],rows[m],strict=True))
            print(c,m,[wins(k) for k in ('conv','held','absolute','bias','worst')],
                  [wins(k,True) for k in ('absolute','bias')],flush=True)
        result.append(r)
    return result


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>未使用の2条件への適用</title>
<style>body{margin:auto;max-width:1080px;padding:16px;font:15px/1.55 system-ui;color:#18364b}h1{font-size:1.48rem}h2{font-size:1.2rem;margin:14px 0 4px}a{color:#0c608b}p{margin:7px 0}select{font:inherit;padding:3px 6px}label{display:inline-block;margin:3px 12px 3px 0}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}div{overflow:auto}th{background:#e5f2f6}th,td{padding:5px;border-bottom:1px solid #c7dce4;text-align:right}th:first-child,td:first-child{text-align:left}.better{color:#006655;background:#edf9f1}.worse{color:#98360f;background:#fff3ee}summary{cursor:pointer}section{border-top:1px solid #c7dce4;margin-top:14px}</style>
<a href="./">進捗とLarge</a>　<a href="study108.html">先に試した条件</a>　<a href="study130.html">Open価格の動く仕組み</a>
<h1>別の木でも、保存時の補正は追加1反復より有利か</h1>
<p>学習済みの確率を相殺・配分する処理を変更せず、初めて試す2条件へ適用。Postflopの継続戦略も別に学習し直しました。比較は各2学習×2組。共通の継続先を使うので、独立した4回の学習ではありません。</p>
<label>比較先 <select id="base"><option value="following">追加1反復</option><option value="all">通常</option></select></label>
<label>混合手の固定元 <select id="fixed"><option value="same">本人の通常</option><option value="other">もう一方の通常</option></select></label>
<label>学習 <select id="learner"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="board"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり、最大席は逸脱利得。混合手はRFIのOpen率10〜90%を固定。絶対差は |Open EV−Fold EV| の平均、符号は差の平均、席別偏りは席ごとの符号付き平均の絶対値を加重平均したもの。緑は比較先より低く、赤は高い値。符号自体は色分けしません。</p><main></main>
<p>補正費は戦略の複製・変換・保存込み、追加1反復は保存を除く学習時間。Heldは独立標本での推定であり、負の値も取り得ます。実運用の8人版と同じ精度・計算量を保証する試験ではありません。</p>
<script>const data=PAYLOAD,titles={N3:'3人 60bb・2.5bb Open・レーキなし',N4:'4人 120bb・3bb Open・BB Ante 1・レーキあり'},names={all:'通常',following:'追加1反復',both:'相殺・配分'},labels=['NashConv','Held','最大席','絶対差','符号','席別偏り'],el=k=>document.getElementById(k),avg=a=>a.reduce((s,v)=>s+v,0)/a.length,ms=x=>(x*1000).toFixed(2);
function render(){const src=el('base').value,other=el('fixed').value==='other',i=+el('learner').value,d=+el('board').value;let html='';for(const x of data){const b=x.bank,t=x.training.filter((z,j)=>i<0||i===j),rows=m=>x.paired[m].filter(r=>(i<0||r.learner===i)&&(d<0||r.draw===b.eval_seed+d)),line=r=>{let q=other?r.other:r;return [r.conv,r.held,r.worst,q.absolute,q.signed,q.bias]},base=rows(src).map(line),test=rows('both').map(line),mean=(arr,j)=>avg(arr.map(r=>r[j])),head=`<tr><th>方式</th>${labels.map(k=>`<th>${k}</th>`).join('')}</tr>`;
html+=`<section><h2>${titles[x.case]}　<a href="holdout-transfer-${x.case}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${t.map(r=>r.seed).join(' / ')}・${t[0].steps}回、継続先 ${b.seed}、採点 ${rows(src).slice(0,d<0?2:1).map(r=>r.draw).join(' / ')}、各${b.eval_boards}ボード。</p><div><table>${head}`;
for(const [m,label] of Object.entries(names)){const arr=rows(m).map(line);html+=`<tr><td>${label}</td>`+labels.map((k,j)=>{let v=mean(arr,j),w=mean(base,j);return `<td class="${m!=='both'||j===4||v===w?'':v<w?'better':'worse'}">${v.toFixed(7)}</td>`}).join('')+'</tr>'}
html+='<tr><td>補正が低い組</td>'+labels.map((k,j)=>j===4?'<td>—</td>':`<td>${test.filter((r,g)=>r[j]<base[g][j]).length}/${test.length}</td>`).join('')+'</tr></table></div>';
html+=`<p>補正費 ${t.map(r=>ms(r.times.both.seconds+r.times.both.save)).join(' / ')}ms、追加1反復 ${t.map(r=>ms(r.next_seconds)).join(' / ')}ms。</p></section>`}document.querySelector('main').innerHTML=html}for(const s of document.querySelectorAll('select'))s.onchange=render;render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(HTML.replace('PAYLOAD',json.dumps(collect(a.records),ensure_ascii=False,allow_nan=False,separators=(',',':'))),encoding='utf-8')
