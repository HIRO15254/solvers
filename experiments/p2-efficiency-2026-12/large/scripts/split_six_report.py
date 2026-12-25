"""Cross-check six-player scores and expose the four seats' very different mixed cohorts."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_train import load
from screen import checksum
from six_effect import ESTIMATORS,summarize


KEYS=('conv','held','absolute','bias','other_abs','other_bias')


def checked(root):
    r=load(root/'split-six.json')
    ref=root/'six-exchange.json'
    prior=load(ref)
    if (checksum(ref)!=r['source'] or r['bank']!=prior['bank'] or r['seeds']!=[71400,71510] or
            r['bank']['eval_boards']!=24 or [t['seed'] for t in r['training']]!=[1603,1613]):
        raise ValueError('wrong six-player reference')
    for t,data,old in zip(r['training'],r['data'],prior['data'],strict=True):
        if (any(data[k]!=v for k,v in old.items()) or len(data['first'])!=2 or t['initial']!=97 or t['steps']!=11 or
                max(t['drift'],t['reconstruction'])>1e-9 or min(t[k] for k in ('capture','compute','elapsed','evaluation'))<=0):
            raise ValueError('reference or prefix changed')
        for k in ESTIMATORS:
            for x,y in zip(data['all'],data['first'],strict=True):
                a,b=x[k],y[k]
                if (mean(b['gains'])!=b['conv'] or mean(b['held_gains'])!=b['held'] or len(b['gains'])!=6 or
                        set(b['seat'])!={'0','3','4','5'} or bool(b['outside'])!=(b['worst']>900)):
                    raise ValueError('invalid seat or price')
                for s,v in b['seat'].items():
                    if any(a['seat'][s][h]!=v[h] for h in ('weight','classes')):
                        raise ValueError('different mixed cohort')
                seats=b['seat'].values()
                for h in ('signed','absolute','bias'):
                    value=sum(v['weight']*(abs(v['signed']) if h=='bias' else v[h]) for v in seats)/sum(v['weight'] for v in seats)
                    if abs(value-b[h])>1e-12:
                        raise ValueError('incorrect weight')
    for k in ESTIMATORS:
        for m in ('all','both','overlay','first'):
            if r['summary'][k][m]!=summarize(r['data'],k,m):
                raise ValueError('aggregate mismatch')
        for mode in ('all','overlay'):
            pairs=[(a[k],b[k]) for d in r['data'] for a,b in zip(d[mode],d['first'],strict=True)]
            print('SIX_COMPARE',k,mode,[sum(y[h]<x[h] for x,y in pairs) for h in KEYS],
                  [round(mean(y[h]-x[h] for x,y in pairs),7) for h in KEYS])
    return r


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>6人150bb｜二期間の補正</title>
<style>body{font:15px/1.55 system-ui;color:#183749;padding:16px;margin:auto;max-width:1050px}a{color:#08568c}h1{font-size:1.55rem;margin:15px 0 6px}h2{font-size:1.14rem;margin-bottom:6px}p{margin:7px 0}label{display:inline-block;margin:6px 12px 5px 0}select{padding:4px;font:inherit}div{overflow:auto}table{font-variant-numeric:tabular-nums;white-space:nowrap;border-collapse:collapse;width:100%}td,th{padding:5px 7px;border-bottom:1px solid #d9e5f0;text-align:right}th{background:#edf4fa}td:first-child,th:first-child{text-align:left}.good{color:#006744}.bad{color:#a83214}small{color:#4b6474}</style>
<a href="./">進捗と8人Large</a>　<a href="study163.html">3・4人の比較</a>　<a href="study165-a.html" target="_blank" rel="noopener">1603の実レンジ</a>　<a href="study165-b.html" target="_blank" rel="noopener">1613の実レンジ</a>
<h1>6人150bb｜最初の11回と残り21回を合成</h1>
<p>1/1/1・3bb Open、4,635判断。各席が初めて動く97判断では、通常32回の行動別コンボ総量を維持。独立学習1623を継続先に固定。32回の短期検証で、実戦向けの収束解ではありません。</p>
<label>学習 <select id="learn"><option value="-1">両方</option><option value="0">1603</option><option value="1">1613</option></select></label><label>ボード <select id="draw"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>採点 <select id="fit"><option value="current">現行条件</option><option value="unit">傾き1</option><option value="anchor">既知平均1点</option><option value="lab">旧研究版</option></select></label><label>比較元 <select id="base"><option value="all">通常32回</option><option value="overlay">相殺・配分＋交換</option></select></label>
<p id="deals"></p><div id="top"></div><p>単位bb。NashConvとHeldは1席あたり。緑は比較元より低下、赤は上昇。通常で10〜90%のRFIを固定し、Open−FoldのEVを集計。偏りは席別の符号平均の絶対値を重み付けした値。右2列は他方の学習で選んだ固定手。</p>
<h2>二期間補正 − 比較元：席別の変化</h2><div id="seats"></div>
<p>固定手の重みはBTNに集中。手数・構成比は学習別に求めてから平均。SB・BBはこのRFI集合に含めません。符号は正ならOpen優位です。</p>
<h2>同じ配りで採点式を替えた場合</h2><div id="checks"></div>
<p>採点式の変更は独立した追加試行ではありません。絶対行動EVが卓上の900bbを超える場合は外挿の不安定性を疑います。Heldの個別推定値は負になる場合があります。</p>
<h2>今回の再現費用</h2><div id="cost"></div><small>11回の復元と独立採点は検証費。Python変換は入出力込み。先頭部分をメモリに保持する時間だけを全変換時間とは扱いません。6人では学習全体の短縮を実測していません。</small>
<script>const z=DATA,el=id=>document.getElementById(id),get=id=>el(id).value,avg=a=>a.reduce((s,x)=>s+x,0)/a.length,cell=(a,b=a,n=6)=>`<td class="${a<b?'good':a>b?'bad':''}">${a.toFixed(n)}</td>`,table=(id,h,body)=>el(id).innerHTML='<table><thead><tr>'+h.split('/').map(a=>`<th>${a}</th>`).join('')+'</tr></thead><tbody>'+body+'</tbody></table>',names={all:'通常32回',overlay:'相殺・配分＋交換',first:'二期間補正'},pos=['BTN','SB','BB','UTG','HJ','CO'];
function render(){const l=+get('learn'),d=+get('draw'),fit=get('fit'),base=get('base'),rows=(m,k=fit)=>z.data.filter((_,i)=>l<0||i===l).flatMap(a=>a[m].filter((_,i)=>d<0||i===d).map(t=>t[k])),value=(m,h,k=fit)=>avg(rows(m,k).map(t=>t[h])),delta=(m,h,k)=>value(m,h,k)-value(base,h,k);
el('deals').textContent='採点seed：'+z.seeds.flatMap((s,i)=>l>=0&&l!==i?[]:d<0?[s,s+1]:[s+d]).join('・')+'（各24ボード）';
table('top','方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り',Object.entries(names).map(([m,t])=>`<tr><td>${t}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(h=>cell(value(m,h),h==='signed'?undefined:value(base,h))).join('')+'</tr>').join(''));
table('seats','席/逸脱差/Held差/手数/構成比 %/絶対差の変化/符号 元/符号 補正',[3,4,5,0,1,2].map(i=>{const v=(m,f)=>avg(rows(m).map(t=>f(t,t.seat[i]))),diff=f=>v('first',f)-v(base,f);return `<tr><td>${pos[i]}</td>`+['gains','held_gains'].map(h=>cell(diff(t=>t[h][i]),0)).join('')+([1,2].includes(i)?'<td colspan="5">対象外</td>':cell(v(base,(_,s)=>s.classes.length),undefined,1)+cell(100*v(base,(t,s)=>s.weight/Object.values(t.seat).reduce((a,b)=>a+b.weight,0)),undefined,2)+cell(diff((_,s)=>s.absolute),0)+[base,'first'].map(m=>cell(v(m,(_,s)=>s.signed))).join(''))+'</tr>'}).join(''));
table('checks','採点式/逸脱差/Held差/絶対差の変化/偏りの変化/900bb超（元→補正）',[...el('fit').options].map(o=>`<tr><td>${o.text}</td>`+['conv','held','absolute','bias'].map(h=>cell(delta('first',h,o.value),0)).join('')+'<td>'+[base,'first'].map(m=>rows(m,o.value).reduce((a,b)=>a+b.outside,0)).join(' → ')+'</td></tr>').join(''));
table('cost','学習/11回復元 s/メモリ複製 ms/変換本体 s/変換全体 s/採点 s',z.training.filter((_,i)=>l<0||l===i).map(t=>`<tr><td>${t.seed}</td>`+[t.elapsed,1000*t.capture,t.compute,t.transform_wall,t.evaluation].map(x=>cell(x,undefined,3)).join('')+'</tr>').join(''))}
document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    a.output.write_text(HTML.replace('DATA',json.dumps(checked(a.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
