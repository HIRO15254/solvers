"""Interactive stable-sign and decision-loss comparison for study 108."""
from argparse import ArgumentParser
from pathlib import Path
import json

from joint_rfi import summarize
from ordered_train import load
from screen import checksum


def checked(root):
    data=load(root/'joint-rfi.json')
    for c in 'BIA':
        src=root/f'joint-export-{c}.json'
        x=data[c]
        ref=load(src)
        if x['source']!=checksum(src):
            raise ValueError('changed study')
        for i,l in enumerate(x['learners']):
            for f in ('same','other'):
                r=l[f]
                hands=r['hands']
                if (len(hands)!=len({(h['seat'],h['hand']) for h in hands}) or r['summary']!=summarize(hands) or
                        any(s!=summarize([h for h in hands if int(h['seat'])==int(k)]) for k,s in r['seats'].items())):
                    raise ValueError('changed hands or summary')
                for h in hands:
                    for k in ('all','both','following'):
                        y=h[k]
                        if abs(y['loss']-h['all']['loss']-y['price']-y['probability']-y['switch'])>1e-12:
                            raise ValueError('decomposition failed')
            l['seed']=ref['training'][i]['seed']
    return data


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>初手の判断の損失</title>
<style>body{margin:auto;max-width:1100px;padding:14px;font:15px/1.56 system-ui;color:#18384c}a{color:#005c85}label{display:inline-block;margin:3px 10px 6px 0}select{padding:3px;font:inherit}p{margin:9px 0}div{overflow:auto}h1{font-size:1.5rem}h2{font-size:1.19rem}table{border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap;width:100%}td,th{text-align:right;padding:4px 7px;border-bottom:1px solid #d7e6eb}th{background:#edf5f9}th:first-child,td:first-child{text-align:left}.neg{color:#953115}.pos{color:#006459}#hands{max-height:500px}thead{position:sticky;top:0}</style>
<a href="./">進捗とLarge</a>　<a href="study108.html">追加1反復と全体の逸脱</a>　<a id="link" target="_blank" rel="noopener">実レンジと差分</a>
<h1>混合手のOpen・Foldを片方の組で選び、もう片方で採点</h1>
<p>80bbの併用は、通常より固定手のEV絶対差が0.000985bb大きい一方、初手の変更で得られる利得は平均0.000295bb低下。ただし学習2では改善せず、98oは両組ともOpen不利です。</p>
<label>木 <select id="c"><option value="I">3人80bb Ante</option><option value="B">3人100bb</option><option value="A">4人150bb Ante</option></select></label>
<label>学習 <select id="l"><option value="-1">2学習平均</option><option value="0">1</option><option value="1">2</option></select></label>
<label>混合手 <select id="f"><option value="same">本人の通常</option><option value="other">別学習の通常</option></select></label>
<label>席 <select id="s"></select></label>
<div id="summary"></div><p>単位bb。「利得」は混合から別組で選んだ行動に初手だけ切り替える値。低いほど変更の余地は小さく、組間で判断が逆なら負にもなります。本人の後続応答は採点対象のまま。初手の確率、次に価格、最後に選び直す行動、の順で通常からの差を分解。両組＋／−は固定手の重みの割合です。</p>
<h2>手別の価格と初手の判断</h2>
<label>戦略 <select id="m"><option value="both">併用</option><option value="following">追加1反復</option><option value="all">通常</option></select></label>
<label>Open−Fold <select id="sign"><option value="any">全て</option><option value="negative">両組で負</option><option value="positive">両組で正</option><option value="split">その他</option></select></label>
<label>順序 <select id="sort"><option value="loss">利得への寄与が大</option><option value="delta">通常より悪化</option><option value="value">利得が大</option></select></label>
<p id="count"></p><div id="hands"></div><p>表の「差」は手別の利得−通常の利得。寄与は混合度とコンボ数で重み付けした値です。手別の絞り込みで上表の固定集合は変わりません。2学習平均は学習を等重みとし、共通の継続先に依存するので真の手の強さを保証しません。</p>
<script>const data=DATA,el=k=>document.getElementById(k),v=k=>el(k).value,names={all:'通常',both:'併用',following:'追加1反復'},seat=['BTN','SB','BB','CO'],num=x=>x.toFixed(6),pct=x=>(x*100).toFixed(2)+'%',cell=x=>`<td class="${x>0?'pos':x<0?'neg':''}">${num(x)}</td>`,table=(h,b)=>'<table><thead><tr>'+h.split('/').map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function show(e){const x=data[v('c')],m=v('m'),f=v('f'),ls=x.learners.filter((l,i)=>+v('l')<0||+v('l')===i);el('link').href=`joint-${v('c')}.html`;if(!e||['c','f','l'].includes(e.target.id)){el('s').innerHTML='<option value="all">全席</option>'+Object.keys(ls[0][f].seats).filter(k=>ls.every(l=>k in l[f].seats)).map(k=>`<option value="${k}">${seat[k]}</option>`).join('')}
const s=v('s'),score=(k,z)=>ls.reduce((a,l)=>a+(s==='all'?l[f].summary:l[f].seats[s])[k][z],0)/ls.length;let html='';for(const [k,name] of Object.entries(names)){html+=`<tr><td>${name}</td>`+['absolute','signed','loss','probability','price','switch'].map(z=>`<td>${num(score(k,z))}</td>`).join('')+`<td>${pct(score(k,'positive'))}</td><td>${pct(score(k,'negative'))}</td></tr>`}el('summary').innerHTML=table('戦略/絶対差/符号/利得/確率分/価格分/選び直し/両組＋/両組−',html);
let rows=[];for(const l of ls){const hands=l[f].hands.filter(h=>s==='all'||+s===h.seat),total=hands.reduce((a,h)=>a+h.weight,0);for(const h of hands){const q=h[m],z=v('sign');if(z!=='any'&&!(z==='split'?!q.negative&&!q.positive:q[z]))continue;const loss=h.weight/total*q.loss/ls.length,delta=q.loss-h.all.loss;rows.push({value:q.loss,loss,delta,html:`<tr><td>${l.seed}</td><td>${seat[h.seat]}</td><td>${h.hand}</td><td>${pct(h.all.open)}</td><td>${pct(q.open)}</td>${cell(q.first)}${cell(q.second)}<td>${num(q.loss)}</td><td>${num(delta)}</td><td>${num(loss)}</td></tr>`})}}
rows.sort((a,b)=>b[v('sort')]-a[v('sort')]);el('count').innerText=`${rows.length}件 ｜ ${names[m]}　寄与合計 ${num(rows.reduce((a,r)=>a+r.loss,0))}bb`;el('hands').innerHTML=table('学習/席/手/通常Open/Open/EV組1/EV組2/利得/差/寄与',rows.map(t=>t.html).join(''));el('hands').scrollTop=0}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    data=checked(args.root)
    args.out.write_text(HTML.replace('DATA',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf-8')
    print(args.out,args.out.stat().st_size)
