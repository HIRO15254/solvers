"""Show cumulative-regret rank reversals, realized all-hand gains and independent re-pricing."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_train import load
from rfi_inversion import MODES,POLICIES,DRAWS
from screen import checksum


def assemble(records):
    data={}
    classes=None
    for c in DRAWS:
        file=records/f'recover-open-{c}.json'
        x=load(file)
        y=load(records/f'rfi-shift-{c}.json')
        if classes is None:
            classes=(y['hands'],y['combos'])
        if y['source']!=checksum(file) or (y['hands'],y['combos'])!=classes:
            raise ValueError('unmatched reports')
        for entry in y['results']:
            m=entry['arm']
            t=x['training'][entry['learner']][m]
            s=str(entry['seat'])
            if t['seed']!=entry['seed'] or s not in t['seats'] or m not in MODES or set(entry['plans'])!=set(POLICIES):
                raise ValueError('unmatched learner')
            meta=t['seats'][s]
            entry['p']=meta['before']
            for name,plan in meta['plans'].items():
                entry['plans'][name]['q']=plan['after']
        data[c]={k:x[k] for k in ('summary','paired')}
        data[c].update(seed=x['bank']['eval_seed'],bank=x['bank']['seed'],local=y['results'])
    return dict(hands=y['hands'],combos=y['combos'],cases=data)


HTML='''<!DOCTYPE html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>初手の順序を修正</title><style>
body{font:15px/1.6 system-ui;max-width:1120px;padding:16px;margin:auto;color:#233b50}a{color:#126399}h1{font-size:1.5rem}h2{font-size:1.2rem}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}p{margin:9px 0}article{margin-top:1em;border-top:1px solid #a1bac9}table{width:100%;font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse}th,td{text-align:right;padding:4px 8px;border-bottom:1px solid #dde5ec}th:first-child,td:first-child{text-align:left}th{background:#eef4f7;position:sticky;top:0}div{max-height:25em;overflow:auto}summary{cursor:pointer}details{margin:10px 0}.good{color:#006755}.bad{color:#a34227}</style>
<a href="./">進捗とLarge</a>　<a href="study121.html">後続の補完方法</a><h1>同じOpen総量で、どの手を入れ替えるか</h1>
<p>学習の前60回と直近20回で共に、利得の高い手ほどOpen率が低くなっている場合に、その2手のOpen率を近づけました。直接は初手の学習利得を使い、再評価は3betまでに手番が戻ったときの後続変更も含めます。外部採点は入れ替えに使いません。</p>
<label>学習法 <select id="arm"><option value="all">通常</option><option value="leverage">HU外挿抑制</option></select></label><label>初手 <select id="seat"><option value="B0">100bb BTN</option><option value="B1">100bb SB</option><option value="D0">40bb BTN</option></select></label><label>学習 <select id="who"><option value="0">1</option><option value="1">2</option></select></label><label>固定集合 <select id="fix"><option value="own">通常</option><option value="other">他方の学習の通常</option></select></label>
<main></main>
<script>const data=PAYLOAD,avg=a=>a.reduce((s,x)=>s+x,0)/a.length,get=id=>document.getElementById(id).value,labels={all:'元',latest:'後続だけ',raw:'後続＋直接',follow:'後続＋再評価'},fmt=(v,d=7)=>v.toFixed(d),pct=v=>fmt(100*v,5)+'%',cell=(v,b=v)=>`<td class="${v<b?'good':v>b?'bad':''}">${fmt(v)}</td>`,table=(header,body)=>`<div><table><thead><tr>${header.split('/').map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
function render(){const [c,s]=get('seat'),m=get('arm'),who=+get('who'),x=data.cases[c],other=get('fix')==='other',list=x.local.filter(r=>r.arm===m&&r.seat===+s),selected=list.find(t=>t.learner===who);let html=`<h2>学習 ${selected.seed}　<a href="inversion-${c}-${m}.html" target="_blank" rel="noopener">全判断・差分レンジ</a></h2><p>独立継続先 ${x.bank}、採点 ${x.seed} と ${x.seed+1}、各24ボード。緑は「後続だけ」より低く、赤は高い値（符号を除く）。固定手は全RFI席。NashConvとHeldは全席の1人あたり。単位bb。</p>`;
function scores(i){let body='',base;const values=key=>{const pair=x.paired[m+'_'+key].filter(t=>i<0||t.learner===i);return ['conv','held','absolute','signed','bias'].map((f,j)=>avg(pair.map(t=>(other&&j>=2?t.other:t)[f]))).concat([avg(pair.map(t=>t.gains[s])),avg(list.filter(t=>i<0||t.learner===i).map(t=>t.plans[key].held))])};base=values('latest');for(const [k,name] of Object.entries(labels))body+=`<tr><td>${name}</td>`+values(k).map((v,j)=>cell(v,j===3?v:base[j])).join('')+'</tr>';return table('方式/NashConv/Held/絶対差/符号/席別偏り/選択席の逸脱/初手Held',body)}
html+=scores(who)+'<details><summary>2学習平均</summary>'+scores(-1)+'</details><p>初手Heldは選んだ席の全169手をコンボ加重。一方で選んだOpenかFoldへの変更利得を他方で測った平均で、負にもなります。SBはその席がRFIできる場面だけの値です。</p>';
let body='';for(const k of ['raw','follow']){const a=selected.plans[k];body+=`<tr><td>${labels[k]}</td><td>${fmt(a.combos,4)}</td>`+a.direct.map(g=>cell(-g,0)).join('')+cell(a.repricing,0)+cell(a.held-selected.plans.latest.held,0)+'</tr>'}html+='<article><h2>初手Heldの変化を分解</h2>'+table('方式/移動コンボ/初手のみ・組1/初手のみ・組2/価格変化など/最終差',body)+'<p>初手のみは元の価格を「後続だけ」に固定した損失差です。組1と組2の平均に、価格変化や選び直しによる差を加えると最終差になります。</p>';
const p=selected.p,base=selected.plans.latest,r=selected.plans.raw,a=selected.plans.follow;let rows=data.hands.map((h,i)=>{const gap=base.gap.map(g=>g[i]);return {h,i,gap,delta:(p[i]-a.q[i])*avg(gap)*data.combos[i]/1326}}).sort((a,b)=>Math.abs(b.delta)-Math.abs(a.delta));body=rows.map(({h,i,gap,delta})=>`<tr><td>${h}</td><td>${pct(p[i])}</td><td>${pct(r.q[i])}</td><td>${pct(a.q[i])}</td><td>${fmt(gap[0],5)}</td><td>${fmt(gap[1],5)}</td>${cell(delta,0)}</tr>`).join('');html+='<h2>手別のOpen率と、変更前のOpen−Fold</h2>'+table('手/後続だけ/直接/再評価/EV組1/EV組2/再評価の損失差',body)+'</article>';document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(HTML.replace('PAYLOAD',json.dumps(assemble(a.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
