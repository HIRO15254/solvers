"""Peer comparison with matched redistribution volume, fixed hand definitions and scores."""
from argparse import ArgumentParser
import json
from pathlib import Path

from next_transfer import MODES,PATHS,comparison
from ordered_report import validate
from ordered_train import load
from screen import checksum


def collect(root):
    results=[]
    for c in 'BIAF':
        doc=root/f'joint-export-{c}.json'
        ref=load(doc)
        r=load(root/f'next-transfer-{c}.json')
        if (r['case']!=c or r['source']!=checksum(doc) or set(r['summary'])!=set(MODES) or
                r['fail']!={k:comparison(r,k,'directed') for k in PATHS} or len(r['banks'])!=2):
            raise ValueError('different experiment')
        validate(r,r['seed'])
        for i,(training,bank,change) in enumerate(zip(ref['training'],r['banks'],r['changes'],strict=True)):
            p=ref['training'][1-i]
            t=bank['receipt']
            b=bank['manifest']
            if (b['peer_seed']!=p['seed'] or t['sha256']['frozen-tables.bin']!=p['frozen'] or
                    t['sha256'][f"prefix-{b['first']}.json"]!=p['prefix'] or t['eval_seed']!=r['seed'] or
                    any(t[k]!=ref['bank'][k] for k in ('binary','threads','eval_boards')) or
                    t['profiles']!=[*[training['profiles'][k] for k in PATHS],change['after']] or
                    change['after'] in training['profiles'].values() or not 0<change['seconds']<change['wall']):
                raise ValueError('different bank, training or substitution')
            if c!='F':
                old=load(root/f'joint-swap-{c}.json')['arms']['peer']['audit'][i]['receipt']
                if old['sha256']!=t['sha256'] or old['eval_seed']==r['seed']:
                    raise ValueError('different continuation or reused evaluation draw')
            for m in change['moved']:
                if m['error']>1e-10 or not 0<m['combos']<=min(m['up'],m['down']):
                    raise ValueError('unequal volume')
        r['seeds']=[t['seed'] for t in ref['training']]
        results.append(r)
        print(c,'max error',max(m['error'] for x in r['changes'] for m in x['moved']),r['fail'])
    return results


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>初手の配分の方向</title>
<style>body{max-width:1100px;margin:auto;padding:14px;font:15px/1.5 system-ui;color:#19384e}a{color:#005b86}h1{font-size:1.55rem}h2{font-size:1.16rem}p{margin:7px 0}label{display:inline-block;margin-right:10px;margin-bottom:6px}select{font:inherit;padding:3px}div{overflow:auto}table{white-space:nowrap;width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse}td,th{padding:4px 6px;text-align:right;border-bottom:1px solid #d5e4e8}td:first-child,th:first-child{text-align:left}th{background:#edf5fa}.up{color:#963914}.down{color:#036554}section{border-top:1px solid #abc3d2;margin-top:15px}summary{cursor:pointer}</style>
<a href="./">進捗とLarge</a>　<a href="study111.html">応答と次回の戦略</a>
<h1>初手で動かす量を保ち、動かす方向だけを変更</h1>
<p>「次回方向」は、通常の初手から次の学習戦略に近づけます。Openを増減するコンボ数は併用と同じで、初手以外は併用の戦略のまま。手の組み合わせによるブロックは含めずに数えます。いずれももう一方の学習の継続先を使い、新しいボード組で採点。</p>
<label>学習 <select id="l"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="d"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="f"><option value="same">本人の通常</option><option value="other">別学習の通常</option></select></label>
<label>比較先 <select id="ref"><option value="both">併用</option><option value="all">通常</option><option value="following">追加1反復</option></select></label>
<p>単位bb。比較先より低い値は緑、高い値は赤。NashConvとHeldは1人あたり。絶対差と符号、席別偏りは固定手のOpen−Fold。別学習の固定手は継続先と共通の学習です。</p><main></main>
<script>const cases=DATA,names={all:'通常',both:'併用',following:'追加1反復',directed:'次回方向'},titles={B:'3人100bb',I:'3人80bb Ante',A:'4人150bb Ante',F:'3人100bb・2.5bb Open'},seat=['BTN','SB','BB','CO'],v=k=>document.getElementById(k).value,avg=x=>x.reduce((s,t)=>s+t,0)/x.length,cell=(x,b)=>`<td class="${x<b?'down':x>b?'up':''}">${x.toFixed(7)}</td>`;
function show(){const l=+v('l'),d=+v('d'),other=v('f')==='other',ref=v('ref');let html='';for(const x of cases){const rows=m=>x.paired[m].filter(t=>(l<0||l===t.learner)&&(d<0||t.draw===x.seed+d)),vals=m=>['conv','held','absolute','signed','bias','worst'].map((k,i)=>avg(rows(m).map(t=>(other&&i>=2&&i<=4?t.other:t)[k]))),base=vals(ref);html+=`<section><h2>${titles[x.case]}　<a target="_blank" rel="noopener" href="next-${x.case}.html">4方式の実レンジと差分</a></h2><p>${x.seeds.map((s,i)=>l<0||i===l?`学習${s} → 継続先${x.seeds[1-i]}`:'').filter(Boolean).join('、')}。採点 ${d<0?x.seed+' / '+(x.seed+1):x.seed+d} 各${x.banks[0].receipt.eval_boards}ボード。</p><div><table><tr><th>方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th><th>最大席逸脱の平均</th></tr>`;for(const [m,name] of Object.entries(names))html+=`<tr><td>${name}</td>`+vals(m).map((n,i)=>cell(n,i===3?n:base[i])).join('')+'</tr>';html+='</table></div><details><summary>席別逸脱・変更コンボ数・最大変化幅</summary><div><table>';const seats=Object.keys(rows('all')[0].gains);html+='<tr><th>方式</th>'+seats.map(s=>`<th>${seat[s]}</th>`).join('')+'</tr>';const gain=(k,s)=>avg(rows(k).map(t=>t.gains[s]));for(const [m,name] of Object.entries(names))html+=`<tr><td>${name}</td>`+seats.map(s=>cell(gain(m,s),gain(ref,s))).join('')+'</tr>';html+='</table></div>';x.changes.forEach((t,i)=>{if(l<0||i===l)html+=`<p>${x.seeds[i]}　${t.moved.map(q=>`${seat[q.seat]} 片道 ${q.combos.toFixed(3)}コンボ、通常から最大${(100*q.max_shift).toFixed(2)}pt`).join(' ／ ')}。</p>`});html+='</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(collect(args.records),allow_nan=False,separators=(',',':'))),encoding='utf-8')
