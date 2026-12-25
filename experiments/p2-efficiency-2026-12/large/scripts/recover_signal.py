"""Compare original and peer post-Open recovery and audit all displayed signals."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from compare import CLASSES
from ordered_train import load
from screen import checksum


def collect(root):
    cases={}
    binaries=set()
    for c in 'IBA':
        ref=root/f'joint-export-{c}.json'
        swap=root/f'joint-swap-{c}.json'
        src=load(swap)
        results={}
        for tag in ('base','peer'):
            r=load(root/f'joint-recover-{c}-{tag}.json')
            binaries.add(r['binary'])
            if r['case']!=c or r['kind']!=tag or r['error']>1e-5 or r['reference']!=checksum(ref) or r['peer']!=checksum(swap):
                raise ValueError('different replay')
            for i,(panel,hands) in enumerate(zip(r['panels'],src['hands'],strict=True)):
                original={(h['seat'],CLASSES[h['hand']]):h for h in hands}
                if len(original)!=len(panel['rows']) or i!=panel['learner']:
                    raise ValueError('different fixed set')
                for row in panel['rows']:
                    prev=original.pop((row['seat'],row['hand']))
                    if row['price']!=prev[tag]['both'] or row['weight']!=prev['weight'] or not 0<=row['next']<=1:
                        raise ValueError('different cohort or sample')
                total=sum(t['weight'] for t in panel['rows'])
                def avg(f):
                    return sum(t['weight']*f(t) for t in panel['rows'])/total
                for m in ('both','next'):
                    for field in ('price','cross'):
                        if abs(avg(lambda t:(t[m]-t['original'])*mean(t[field]))-panel['signals'][m][field])>1e-12:
                            raise ValueError('different signal')
                for field,t in [('price',panel['summary']),('best',panel['summary']['same']),('cross',panel['summary']['cross'])]:
                    if abs(avg(lambda row:mean(max(0,-x) for x in row[field]))-t['negative'])>1e-12:
                        raise ValueError('different deficit')
            results[tag]=r['panels']
            print(c,tag,r['error'],*[round(mean(panel['summary'][k]['negative'] if k else panel['summary']['negative'] for panel in r['panels']),7) for k in ('','same','cross')],
                  *[round(mean(panel['signals'][k][f] for panel in r['panels']),7) for k in ('both','next') for f in ('price','cross')])
        cases[c]=dict(results,seeds=[t['seed'] for t in load(ref)['training']])
    if len(binaries)!=1:
        raise ValueError('different recovery binaries')
    return cases


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Open後の応答と次の学習戦略</title>
<style>body{margin:auto;max-width:1100px;padding:14px;color:#16374a;font:15px/1.55 system-ui}a{color:#005980}h1{font-size:1.5rem}h2{font-size:1.2rem}label{display:inline-block;margin:2px 12px 5px 0}select{font:inherit;padding:3px}div{overflow:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}th,td{text-align:right;padding:4px 6px;border-bottom:1px solid #d6e5ea}thead{position:sticky;top:0}th{background:#edf4f8}td:first-child,th:first-child{text-align:left}#detail{max-height:500px}p{margin:9px 0}.neg{color:#9a3611}.pos{color:#005c42}</style>
<a href="./">進捗とLarge</a>　<a href="study110.html">継続先の違い</a>　<a id="link" target="_blank" rel="noopener">実レンジと差分</a>
<h1>Open後に自分のPF応答を選び直しても、不利な手は残るか</h1>
<p>併用から初手以外の本人のPFを選び直し、Open−Foldを再計算。相手・ポストフロップの戦略は固定。「同じ組」は採点組で選ぶ楽観的な比較、「別組」はもう一方で選んだ応答で採点します。</p>
<label>木 <select id="c"><option value="I">3人80bb Ante</option><option value="B">3人100bb</option><option value="A">4人150bb Ante</option></select></label>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label>
<div id="summary"></div><p>単位bb。負の大きさはmax(0, Fold−Open)を元の固定手で重み付けした平均。右の2列は各価格でOpen確率だけを通常から併用・次の学習戦略へ動かしたときの利得。次の学習戦略は累積平均ではなく1回の方策です。全員を変更した効果ではありません。</p>
<h2>手ごとのOpen率と2組のEV</h2>
<label>継続先 <select id="b"><option value="base">元</option><option value="peer">もう一方の学習</option></select></label>
<label>絞り込み <select id="f"><option value="any">全て</option><option value="stay">応答を変えても全て負</option><option value="save">元は両組負、別組選択で両組正</option><option value="open">次は純粋Open</option><option value="fold">次は純粋Fold</option></select></label>
<label>順序 <select id="sort"><option value="low">別組で選び低い順</option><option value="high">別組で選び高い順</option><option value="gain">別組での回復が大きい順</option></select></label>
<p id="count"></p><div id="detail"></div><p>次は通常からもう1反復進めたときの両時点の累積平均を使い、反復番号の二乗による加重を逆算。以降の学習で実際に選ぶ頻度を示すもので、次の1反復後の平均でも推奨する戦略でもありません。</p>
<script>const data=DATA,el=k=>document.getElementById(k),v=k=>el(k).value,avg=a=>a.reduce((u,b)=>u+b,0)/a.length,num=x=>x.toFixed(6),cell=x=>`<td>${num(x)}</td>`,pct=x=>(100*x).toFixed(2)+'%',seat=['BTN','SB','BB','CO'],pair=a=>a.map(x=>`<td class="${x<0?'neg':'pos'}">${num(x)}</td>`).join(''),table=(h,b)=>'<table><thead><tr>'+h.split('/').map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function show(){const c=v('c'),x=data[c],ls=[0,1].filter(i=>+v('l')<0||i===+v('l'));el('link').href=`joint-${c}.html`;let html='';for(const [k,name] of Object.entries({base:'元',peer:'他方'})){const ms=ls.map(i=>x[k][i]);for(const [m,title] of Object.entries({price:'そのまま',best:'同じ組',cross:'別組'})){const q=ms.map(t=>m==='price'?t.summary:t.summary[m==='cross'?'cross':'same']);html+=`<tr><td>${name}</td><td>${title}</td>`+['negative','absolute','signed'].map(z=>cell(avg(q.map(a=>a[z])))).join('')+(m==='best'?'<td>―</td><td>―</td>':['both','next'].map(z=>cell(avg(ms.map(a=>a.signals[z][m])))).join(''))+'</tr>'}}el('summary').innerHTML=table('継続先/応答選択/負の大きさ/絶対差/符号/併用の利得/次の利得',html);
let rows=[];for(const i of ls){for(const r of x[v('b')][i].rows){if(!({any:true,stay:Math.max(...r.price,...r.cross,...r.best)<0,save:Math.max(...r.price)<0&&Math.min(...r.cross)>0,open:r.next>1-1e-10,fold:r.next<1e-10})[v('f')])continue;const h=avg(r.cross);rows.push({high:h,low:-h,gain:h-avg(r.price),html:`<tr><td>${x.seeds[i]}</td><td>${seat[r.seat]}</td><td>${r.hand}</td><td>${pct(r.original)}</td><td>${pct(r.both)}</td><td>${pct(r.next)}</td>${pair(r.price)}${pair(r.best)}${pair(r.cross)}</tr>`})}}rows.sort((a,b)=>b[v('sort')]-a[v('sort')]);el('count').innerText=rows.length+'件';el('detail').innerHTML=table('学習/席/手/通常/併用/次/元1/元2/同じ1/同じ2/別組1/別組2',rows.map(r=>r.html).join(''));el('detail').scrollTop=0}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(collect(args.root),separators=(',',':'),allow_nan=False)),encoding='utf-8')
