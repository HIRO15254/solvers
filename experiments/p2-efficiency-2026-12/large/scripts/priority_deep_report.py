"""Display long-run results with selector identities independent of the learner dropdown."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from priority_deep import KEYS,checksum,load


def checked(root,c):
    path=root/f'split-flow-{c}.json'
    original=load(path)
    r=load(root/f'priority-deep-{c}.json')
    if (checksum(path)!=r['source'] or r['allocation']!=checksum(root/f'balance-deep-{c}.json') or
            any(r['bank'][k]!=original['bank'][k] for k in KEYS) or
            any(max(t['matched'],t['drift'])>1e-10 or t['seconds']<=0 or t['wall']<t['seconds'] for t in r['training'])):
        raise ValueError('wrong evaluation or transfer')
    r['panel'].update({k:original['paired'][k] for k in ('all','first')})
    r['fixed']=[859,863] if c=='A' else [v['seed'] for v in r['training']]
    groups=[]
    for i,v in enumerate(r['panel']['all'][::2]):
        groups.append({s:(z['classes'],z['weight']) for s,z in v['seat'].items()})
    for m,panel in r['panel'].items():
        if len(panel)!=4:
            raise ValueError('incomplete price series')
        for i,v in enumerate(panel):
            if v['learner']!=i//2 or v['draw']!=r['bank']['eval_seed']+i%2 or abs(mean(v['gains'].values())-v['conv'])>1e-10:
                raise ValueError('bad seat aggregation')
            for j,u in enumerate((v,v['other'])):
                if {s:(z['classes'],z['weight']) for s,z in u['seat'].items()}!=groups[i//2^j]:
                    raise ValueError('different mixed classes')
                seats=u['seat'].values()
                for k in ('bias','absolute','signed'):
                    value=sum(z['weight']*(abs(z['signed']) if k=='bias' else z[k]) for z in seats)/sum(z['weight'] for z in seats)
                    if abs(value-u[k])>1e-12:
                        raise ValueError('weighting mismatch')
    for m in ('all','allocate','first'):
        for j,seed in enumerate(r['fixed']):
            pairs=[(a if a['learner']==j else a['other'],b if b['learner']==j else b['other']) for a,b in zip(r['panel']['priority'],r['panel'][m],strict=True)]
            print('LONG_SELECTOR',c,m,seed,[(round(mean(x[k]-y[k] for x,y in pairs),7),sum(x[k]<y[k] for x,y in pairs)) for k in ('absolute','bias')])
    return r


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>優先配分の長期検証</title>
<style>body{font:15px/1.55 system-ui;color:#1a384b;max-width:1050px;margin:auto;padding:16px}h1{font-size:1.55rem}h2{font-size:1.13rem;margin-bottom:6px}a{color:#075f8d}p{margin:8px 0}label{display:inline-block;margin:5px 10px 5px 0}select{font:inherit;padding:3px}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;border-bottom:1px solid #dce8ef;text-align:right}th:first-child,td:first-child{text-align:left}th{background:#eef6fa}.better{color:#006741}.worse{color:#9e3816}</style>
<a href="./">進捗とLarge</a>　<a href="study168.html">前の4条件</a>　<a href="study169.html">継続先を替えた結果</a>
<h1>優先配分を長い別学習に移す</h1><p>手番別の移動量を配分型と同じに保ち、二期間補正と一致する手を優先。前の検査から方式は変えていません。4人は150bb・1/1/1、3人は100bb・通常ブラインド。ともに3bb Open。</p>
<label>木 <select id="tree"><option value="A">4人・128回</option><option value="B">3人・256回</option></select></label><label>比較元 <select id="base"><option value="all">通常</option><option value="allocate">同量の配分型</option><option value="first">二期間補正</option></select></label><label>学習 <select id="g"><option value="-1">両方</option><option value="0">1つ目</option><option value="1">2つ目</option></select></label><label>採点 <select id="d"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<p id="condition"></p><h2>優先配分 − 比較元（bb）</h2><div id="diff"></div>
<p>緑は低下、赤は上昇。括弧は低下した評価組の数。固定手を替えてもNashConvとHeldは同じ採点値で、試行数は増えません。どちらも1席あたり。</p>
<label>詳細の固定手 <select id="cohort"><option value="-1">両集合の等重み平均</option><option value="0">1つ目</option><option value="1">2つ目</option></select></label><div id="raw"></div>
<p>固定手は10〜90%の混合RFI。符号はOpen−Fold、偏りは席ごとの符号平均の絶対値に固定重みを掛けて平均。Heldは別標本による推定値で、負になる場合があります。</p>
<h2>優先配分 − 比較元：席別の差</h2><div id="seat"></div>
<h2>実レンジと追加費用</h2><div id="cost"></div><p>転用量は配分型との差を、通常の本人到達と手の組合せ数で積算した延べコンボ。Pythonでの計算。入出力込みの時間にも通常と二期間の元戦略の作成は含めません。</p>
<script>const z=DATA,el=id=>document.getElementById(id),get=id=>el(id).value,avg=a=>a.reduce((n,x)=>n+x,0)/a.length,cell=(a,b=a,s='')=>`<td class="${a<b?'better':a>b?'worse':''}">${a.toFixed(7)}${s}</td>`,table=(id,h,b)=>el(id).innerHTML='<table><thead><tr>'+h.split('/').map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>',modes={all:'通常',allocate:'配分型',first:'二期間補正',priority:'優先配分'},pos=['BTN','SB','BB','CO'];
function paint(){const c=get('tree'),t=z[c],g=+get('g'),d=+get('d'),b=get('base'),q=+get('cohort'),rows=m=>t.panel[m].filter((r,i)=>(g<0||r.learner===g)&&(d<0||i%2===d)),getGroup=(v,j)=>v.learner===j?v:v.other,measure=(v,j,k,s)=>{if(k==='conv'||k==='held')return v[k];if(k==='gain')return v.gains[s];const f=u=>s==null?u[k]:k==='bias'?Math.abs(u.seat[s].signed):u.seat[s][k];return j<0?(f(v)+f(v.other))/2:f(getGroup(v,j))},vals=(m,j,k,s)=>rows(m).map(v=>measure(v,j,k,s)),delta=(j,k,s)=>{const a=vals('priority',j,k,s),x=vals(b,j,k,s),diff=a.map((v,i)=>v-x[i]);return cell(avg(diff),0,` (${diff.filter(v=>v<0).length}/${a.length})`)};
el('condition').textContent=`採点 ${[...new Set(rows(b).map(v=>v.draw))].join('・')} 各${t.bank.eval_boards}ボード。`+(c==='A'?'固定手は検証対象と異なる2学習で選択。':'固定手は検証する2学習の通常戦略からそれぞれ選択。');
const ks=['conv','held','absolute','bias'];table('diff','固定手の選定seed/NashConv/Held/固定絶対差/偏り',[-1,0,1].map(j=>`<tr><td>${j<0?'両集合平均':t.fixed[j]}</td>`+ks.map(k=>delta(j,k)).join('')+'</tr>').join(''));
t.fixed.forEach((seed,i)=>el('cohort').options[i+1].text=`選定 ${seed}`);table('raw','方式/NashConv/Held/固定絶対差/偏り/符号',Object.entries(modes).map(([m,name])=>`<tr><td>${name}</td>`+[...ks,'signed'].map(k=>cell(avg(vals(m,q,k)),k==='signed'?undefined:avg(vals(b,q,k)))).join('')+'</tr>').join(''));
table('seat','席/逸脱差/固定絶対差の変化/偏りの変化',Object.keys(rows(b)[0].gains).map(s=>`<tr><td>${pos[s]}</td>`+delta(q,'gain',s)+(s in rows(b)[0].seat?delta(q,'absolute',s)+delta(q,'bias',s):'<td colspan="2">RFI対象外</td>')+'</tr>').join(''));
table('cost','学習/転用量/計算 ms/入出力込み ms',t.training.map((v,i)=>g<0||g===i?`<tr><td><a target="_blank" rel="noopener" href="study170-${c}-${'ab'[i]}.html">${v.seed} 実レンジ</a></td>`+[v.reassigned,v.seconds*1000,v.wall*1000].map(x=>`<td>${x.toFixed(3)}</td>`).join('')+'</tr>':'').join(''))}
document.addEventListener('change',paint);paint()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    data={c:checked(a.records,c) for c in 'AB'}
    a.output.write_text(HTML.replace('DATA',json.dumps(data,allow_nan=False,separators=(',',':'))),encoding='utf-8')
