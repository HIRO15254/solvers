"""Show native export and one-extra-step comparisons without conflating fresh runs and reproduction."""
from argparse import ArgumentParser
import json
from pathlib import Path

from joint_export import SEEDS,PATHS
from ordered_report import validate
from ordered_train import load
from pure_horizon import comparison
from screen import checksum


def collect(root):
    items=[]
    binaries=set()
    for c,(start,seed) in SEEDS.items():
        d=load(root/f'joint-export-{c}.json')
        bank=d['bank']
        validate(d,seed)
        if (d['case']!=c or bank['eval_seed']!=seed or len({bank['seed'],start,start+10,seed,seed+1})!=5 or
                d['fail']!={m:comparison(d,m,'both') for m in ('all','following')} or len(d['training'])!=2):
            raise ValueError('unexpected scoring order')
        hashes=[]
        for i,r in enumerate(d['training']):
            binaries.add((r['binary'],bank['binary']))
            times=r['times']['both']
            if (r['seed']!=start+10*i or r['steps']!=(56 if c=='A' else 80) or
                    min(r['next_seconds'],r['second'],r['copy'],times['seconds'],times['save'])<=0 or
                    max(r['adjusted_error'],r['combined_error'],r['mass_error'])>1e-10):
                raise ValueError('different arm or failed equivalence')
            hashes.extend(r['profiles'][m] for m in (('both',) if c=='F' else PATHS))
        if hashes!=bank['profiles']:
            raise ValueError('different evaluation input')
        if c=='F':
            source=root/'pure-horizon-F.json'
            ref=load(source)
            timing=load(root/'pure-horizon-cost.json')['measurements']
            if (checksum(source)!=d['source'] or any(bank[k]!=ref['bank'][k] for k in ('seed','binary','sha256','eval_seed','threads','eval_boards')) or
                    any(d['paired'][k]!=ref['paired'][k] for k in ('all','following')) or
                    any(t['oracle']>1e-10 or t['old']!=p['total'] for t,p in zip(d['training'],timing,strict=True)) or
                    d['oracle']!=max(abs(x[k]-y[k]) for x,y in zip(d['paired']['both'],ref['paired']['both'],strict=True)
                                     for k in ('conv','held','absolute','signed','bias'))):
                raise ValueError('different reproduction source')
        items.append(d)
        print(c,d['fail'],[round(1000*(x['times']['both']['seconds']+x['times']['both']['save']),4) for x in d['training']])
    if len(binaries)!=1:
        raise ValueError('different executables')
    return items


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>併用の直接計算と1反復</title>
<style>body{max-width:1120px;margin:auto;padding:14px;font:15px/1.55 system-ui;color:#193948}a{color:#065f8d}h1{font-size:1.5rem}h2{font-size:1.18rem}label{display:inline-block;margin:4px 14px 5px 0}select{font:inherit;padding:3px}p{margin:8px 0}section{border-top:1px solid #bdd0da;margin-top:14px}div{overflow:auto}table{white-space:nowrap;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:right;border-bottom:1px solid #d4e1e6;padding:5px 7px}td:first-child,th:first-child{text-align:left}th{background:#ebf5f7}.down{color:#066653}.up{color:#953115}summary{cursor:pointer}details{margin-top:10px}</style>
<a href="./">進捗とLarge</a>　<a href="study107.html">長期での各補正の寄与</a>
<h1>同じ学習から、補正するか、もう1反復するか</h1>
<p>研究版で最終反復の直前に記録した戦略に対し、正の後悔が1つだけの応答の相殺と、全手番での配分型を続けて実行。併用は初手の確率も変更します。学習には戻しません。通常と追加1反復は同じ実行の前後です。</p>
<label>対象 <select id="tree"><option value="all">全件</option><option value="new">新しい学習</option><option value="old">再現確認</option></select></label>
<label>学習 <select id="g"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="d"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="f"><option value="same">本人の元</option><option value="other">別学習の元</option></select></label>
<label>比較先 <select id="ref"><option value="following">追加1反復</option><option value="all">通常</option></select></label>
<p>単位bb。NashConvとHeldは1人あたり。通常の初手で混合する手と重みを固定し、Open−Foldの絶対差と符号付き平均、席別符号平均の絶対値を表示。比較先より低い値は緑、高い値は赤（符号を除く）。</p>
<main></main><p>併用費は複製から補正と保存まで。追加1反復は直前の学習終了から次の終了までの実測から計測用コピーを除き、保存は含めません。学習に対して独立のポストフロップ戦略で採点し、評価時間はどちらにも含めていません。</p>
<script>const items=DATA,titles={B:'3人100bb',I:'3人80bb・Ante',A:'4人150bb・Ante',F:'3人100bb・2.5bb Open'},names={all:'通常',both:'併用',following:'追加1反復'},seats=['BTN','SB','BB','CO'],val=k=>document.getElementById(k).value,avg=xs=>xs.reduce((a,b)=>a+b)/xs.length,ms=t=>(t*1000).toFixed(3),cell=(v,base)=>`<td class="${v<base?'down':v>base?'up':''}">${v.toFixed(7)}</td>`;
function show(){let html='';const tree=val('tree'),g=+val('g'),d=+val('d'),other=val('f')==='other',ref=val('ref');for(const x of items){const old=x.case==='F';if(tree==='new'&&old||tree==='old'&&!old)continue;const train=x.training.filter((t,i)=>g<0||i===g),rows=m=>x.paired[m].filter(t=>(g<0||g===t.learner)&&(d<0||t.draw===x.bank.eval_seed+d)),vs=m=>['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows(m).map(t=>(i>1&&other?t.other:t)[k]))),base=vs(ref),n=train[0].steps;html+=`<section><h2>${old?'再現確認':'新規'} ｜ ${titles[x.case]}・${n}→${n+1}回　<a target="_blank" rel="noopener" href="joint-${x.case}.html">実レンジと差分</a></h2><p>学習 ${train.map(t=>t.seed).join(' / ')}、継続先 ${x.bank.seed}、各${x.bank.eval_boards}ボード。</p><div><table><tr><th>方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th></tr>`;
for(const [m,title] of Object.entries(names)){html+=`<tr><td>${title}</td>`+vs(m).map((v,i)=>cell(v,i===3?v:base[i])).join('')+'</tr>'}html+=`</table></div><p>併用（保存込み） ${train.map(t=>ms(t.times.both.seconds+t.times.both.save)).join(' / ')}ms、追加1反復 ${train.map(t=>ms(t.next_seconds)).join(' / ')}ms。</p><p>併用が${names[ref]}に対して未達（全組）：${x.fail[ref].join('・')||'なし'}</p>`;
html+='<details><summary>席ごとの逸脱、計算時間と検算</summary><div><table><tr><th>方式</th>';const seatKeys=Object.keys(rows('all')[0].gains);html+=seatKeys.map(k=>`<th>${seats[k]}</th>`).join('')+'</tr>';const by=(m,k)=>avg(rows(m).map(t=>t.gains[k]));for(const [m,name] of Object.entries(names))html+=`<tr><td>${name}</td>`+seatKeys.map(k=>cell(by(m,k),by(ref,k))).join('')+'</tr>';html+='</table></div><div><table><tr><th>学習</th><th>第2段階 s</th><th>併用計算 ms</th><th>保存 ms</th><th>最大確率差</th></tr>';for(const t of train)html+=`<tr><td>${t.seed}</td><td>${t.second.toFixed(3)}</td><td>${ms(t.times.both.seconds)}</td><td>${ms(t.times.both.save)}</td><td>${t.combined_error.toExponential(2)}</td></tr>`;html+='</table></div><p>最大確率差は相殺の出力に別計算で配分型を適用したものとの差です。</p>';if(old)html+=`<p>以前の2段階の計算と保存 ${train.map(t=>ms(t.old)).join(' / ')}ms。以前の併用と全標本で採点5指標の最大差は ${x.oracle.toExponential(2)}bb。</p>`;html+='</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.records),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
