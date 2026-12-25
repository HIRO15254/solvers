"""Expose the overlay's incremental value rather than crediting it with the previous method's gain."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_report import validate
from ordered_train import load
from overlay_inversions import CASES,ORDER,SEEDS,sources
from screen import checksum


def collect(records):
    cases={}
    for c in CASES:
        z=load(records/f'overlay-inversions-{c}.json')
        _,ref=sources(Path(),records,c,'a')
        old=load(ref)
        if z['case']!=c or z['source']!=checksum(ref) or any(z['bank'][k]!=old['bank'][k] for k in ('seed','sha256','eval_seed','eval_boards','threads','binary')):
            raise ValueError('different training or grading')
        validate(z,z['bank']['eval_seed'])
        for key in ('summary','paired'):
            if z[key]['all']!=old[key]['all' if c in SEEDS else 'all_all'] or (c in SEEDS and z[key]['swap']!=old[key]['both']):
                raise ValueError('unmatched historical controls')
        if z['bank']['profiles']!=[r['profiles'][k] for r in z['training'] for k in ORDER[(2 if c in SEEDS else 1):]]:
            raise ValueError('different new profile order')
        for t in z['training']:
            if max(t['mass'],t['overlay']['oracle'],t['overlay']['drift'])>1e-10 or t['overlay']['nodes']!=t['swap']['nodes']:
                raise ValueError('different constraint or intervention')
        cases[c]=z
        for metric in ('conv','held','absolute','bias'):
            a,b,j,k=[z['summary'][m][metric] for m in ORDER]
            print('OVERLAY_DELTA',c,metric,'alone/additional/interaction',*(round(x,8) for x in (b-a,k-j,(k-j)-(b-a))))
    for comp in ORDER[:-1]:
        pairs=[(a,b) for z in cases.values() for a,b in zip(z['paired'][comp],z['paired']['overlay'],strict=True)]
        for field in ('conv','held','absolute','bias','other_abs','other_bias'):
            def get(r):
                if field.startswith('other_'):
                    return r['other']['absolute' if field=='other_abs' else 'bias']
                return r[field]
            diff=[get(b)-get(a) for a,b in pairs]
            print('OVERLAY_CHECK',comp,field,sum(v<0 for v in diff),'of',len(diff),'min/max',min(diff),max(diff))
    return cases


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>初手交換を重ねた効果</title>
<style>body{font:15px/1.6 system-ui;color:#213949;max-width:1140px;margin:auto;padding:16px}a{color:#1661a2}h1{font-size:1.5rem}h2{font-size:1.25rem}label{display:inline-block;margin:3px 12px 3px 0}select{font:inherit;padding:3px}section{border-top:1px solid #abbdc6;margin-top:1.1em}p{margin:8px 0}div{overflow:auto}table{white-space:nowrap;font-variant-numeric:tabular-nums;width:100%;border-collapse:collapse}th,td{text-align:right;padding:4px 8px;border-bottom:1px solid #d6e4e9}td:first-child,th:first-child{text-align:left}th{background:#ebf3f8}summary{cursor:pointer;margin-top:8px}.good{color:#086846}.bad{color:#b03f19}</style>
<a href="./">進捗とLarge</a>　<a href="study123.html">初手交換</a>　<a href="study108.html">相殺・配分</a><h1>既存の補正に初手交換を加えると、さらに改善するか</h1>
<p>通常の学習結果から4通りに分岐。交換は各席で最初に迎える手番、相殺は本人の後続、配分は全判断が対象です。併用は相殺・配分後の確率から交換するペアを計算し直します。学習自体には戻しません。木ごとに独立継続先・採点組・固定手を全案で共通にしています。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>固定手 <select id="f"><option value="own">同じ学習の通常</option><option value="other">別学習の通常</option></select></label><label>色の基準 <select id="b"><option value="joint">相殺・配分</option><option value="swap">交換</option><option value="all">通常</option></select></label>
<p>単位bb。NashConv・Heldは1人あたり、緑は選んだ基準より低く、赤は高い値。符号は色分けしません。「追加分」は常に併用−相殺・配分です。過去の採点と同じボードを使った比較で、独立な追試ではありません。</p><main></main>
<script>const data=PAYLOAD,get=k=>document.getElementById(k).value,avg=v=>v.reduce((s,n)=>s+n,0)/v.length,title={A:'4人150bb Ante',I:'3人80bb Ante',B:'3人100bb 通常ブラインド',D:'3人40bb Ante'},plans={all:'通常',swap:'交換',joint:'相殺・配分',overlay:'併用'},table=(head,body)=>`<div><table><thead><tr>${head.split('/').map(t=>`<th>${t}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`,row=(name,v,base,skip=-1)=>`<tr><td>${name}</td>`+v.map((a,j)=>`<td class="${j===skip?'':a<base[j]?'good':a>base[j]?'bad':''}">${a.toFixed(7)}</td>`).join('')+'</tr>';
function render(){const l=+get('l'),d=+get('d'),other=get('f')==='other',base=get('b');let out='';for(const c of ['A','I','B','D']){const z=data[c],seats=c==='A'?['BTN','SB','BB','CO']:['BTN','SB','BB'],learn=z.training.filter((t,i)=>l<0||i===l),first=z.bank.eval_seed,means={},gains={};for(const k of Object.keys(plans)){const panel=z.paired[k].filter(t=>(l<0||t.learner===l)&&(d<0||t.draw===first+d));means[k]=['conv','held','absolute','signed','bias'].map((m,i)=>avg(panel.map(t=>(other&&i>1?t.other:t)[m])));gains[k]=seats.map((s,i)=>avg(panel.map(t=>t.gains[i])))}const delta=(a,b)=>a.map((v,i)=>v-b[i]),alone=delta(means.swap,means.all),added=delta(means.overlay,means.joint),head='方式/NashConv/Held/絶対差/符号/席別偏り';out+=`<section><h2>${title[c]}　<a href="overlay-inversions-${c}.html" target="_blank" rel="noopener">実レンジと差分</a></h2><p>学習 ${learn.map(t=>t.seed).join('・')}、継続先 ${z.bank.seed}、採点 ${first}・${first+1}、各${z.bank.eval_boards}ボード。追加の交換計算 ${learn.map(t=>(1000*t.overlay.seconds).toFixed(2)).join('・')} ms（入力・出力・履歴収集は別）。</p>`;out+=table(head,Object.entries(plans).map(([k,n])=>row(n,means[k],means[base],3)).join('')+row('追加分',added,added.map(()=>0),3));out+='<details><summary>席別の逸脱と、交換単独の効果との差</summary>'+table('方式/'+seats.join('/'),Object.entries(plans).map(([k,n])=>row(n,gains[k],gains[base])).join(''))+'<p>相互作用は追加分−交換単独の差。負は併用で低下幅が大きいことを示します。</p>'+table(head,row('交換−通常',alone,alone.map(()=>0),3)+row('相互作用',delta(added,alone),alone.map(()=>0),3))+'</details></section>'}document.querySelector('main').innerHTML=out}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(collect(a.records),separators=(',',':'),allow_nan=False)),encoding='utf-8')
