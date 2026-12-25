"""Verify score order, strategy identity, and compensation limits before comparing all scopes."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_report import validate
from ordered_train import load
from reply_holdout import TEST
from reply_match import VARIANTS
from reply_replay import PLAN
from screen import checksum
from transfer_report import check


def collect(root):
    panels=[]
    effects=load(root/'reply-match-effect.json')
    for case in (*PLAN,*TEST):
        path=root/f'reply-match-{case}.json'
        d=load(path)
        external=case in TEST
        bank=d['bank']
        seed=TEST[case] if external else PLAN[case][1]
        validate(d,seed)
        if d['case']!=case or bank['eval_seed']!=seed:
            raise ValueError('wrong trial')
        variants=('matched',) if external else VARIANTS
        if d['fail']!={m:check(d,m) for m in variants}:
            raise ValueError('wrong gate')
        if external:
            expected=[f for row in d['training'] for f in (row['fixed'],row['matched']['after'])]
            first=[t['first'] for t in d['training']]
            d['meta']=[dict(t,seconds=t['first']['seconds']) for t in d['training']]
        else:
            before=root/f'reply-{case}.json'
            control=load(before)
            if (d['source']!=checksum(before) or any(control['bank'][k]!=bank[k] for k in ('sha256','binary','eval_boards','threads','eval_seed'))
                    or any(d['paired'][k]!=v for k,v in control['paired'].items())):
                raise ValueError('different starting strategy, evaluation or proposal')
            bank['seed']=control['bank']['seed']
            expected=[t[m]['after'] for t in d['training'] for m in variants]
            first=d['meta']=control['training']
            d['effects']={}
            for m in variants:
                e=effects[m][case]
                if e['source']!=checksum(path):
                    raise ValueError('wrong gain attribution')
                for x,a,b in zip(e['rows'],d['paired']['all'],d['paired'][m],strict=True):
                    if (x['learner'],x['draw'])!=(a['learner'],a['draw']) or abs(mean(s['own']+s['rest'] for s in x['seats'])-b['conv']+a['conv'])>1e-6:
                        raise ValueError('misaligned price groups')
                d['effects'][m]=e['rows']
        if expected!=bank['profiles'] or len({bank['seed'],*(x['learner'] for x in d['meta'])})!=3:
            raise ValueError('unmatched training or continuation')
        for t,f in zip(d['training'],first,strict=True):
            for m in variants:
                x=t[m]
                if (x['source']!=f['source'] or x['raw']!=f['after'] or not 0<x['retained']<=x['proposed']
                        or not 0<x['changed']<=x['rows'] or x['local']>1.e-10 or m=='closing' and x['drift']>1.e-10):
                    raise ValueError('invalid balanced update')
        print(case,d['fail'],[round(1e6*(r['conv']-d['summary']['all']['conv']),3) for r in d['summary'].values()])
        panels.append(d)
    return panels


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>応答の相殺と手番ごとの総量</title>
<style>body{max-width:1120px;margin:auto;padding:16px;font:15px/1.55 system-ui;color:#21394a}h1{font-size:1.45rem}h2{font-size:1.15rem}p{margin:9px 0}a{color:#10659b}label{display:inline-block;margin:3px 10px 4px 0}select{padding:4px;font:inherit}section{border-top:1px solid #b2c3cb;margin-top:15px}div{overflow:auto}table{white-space:nowrap;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:5px 7px;border-bottom:1px solid #d6e1e5;text-align:right}td:first-child,th:first-child{text-align:left}th{background:#edf5f7}details{margin-top:10px}summary{cursor:pointer}.bad{color:#983114}.good{color:#0b6752}</style>
<a href="./">進捗とLarge</a>　<a href="study102.html">無制約の補正</a>
<h1>応答の変更を同じ手番で相殺する</h1>
<p>初手は固定。学習履歴から後続応答を変えるとき、例えばFoldからCallに移す分とCallからFoldに移す分を同じコンボ数に制限します。「終了」はさらに、どちらを選んでも本人が再行動しない組に限定します。相手のカード除去は補正時の総量には含めません。</p>
<label>条件 <select id="part"><option value="all">全条件</option><option value="new">追試のみ</option><option value="old">元の比較のみ</option></select></label>
<label>学習 <select id="g"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード <select id="d"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定混合手 <select id="f"><option value="same">同じ学習の通常版</option><option value="other">別学習の通常版</option></select></label>
<p>単位bb。NashConvとHeldは1人あたり。固定絶対差はOpen−Foldの絶対値、偏りは席ごとの符号付き平均の絶対値。価格の差は小さいので、学習別・ボード別でも確認できます。追試では相殺だけを検証しました。</p><main></main>
<script>
const data=DATA,titles={B:'3人100bb',D:'3人40bb',A:'4人150bb',X:'3人40bb・ブラインド限定の反例',C:'3人100bb・レーキなし',E:'3人200bb',V:'4人150bb・別学習'},names={all:'元',last:'無制約',matched:'相殺',closing:'終了'},get=x=>document.getElementById(x).value,avg=x=>x.reduce((a,b)=>a+b)/x.length,cell=(v,r=0)=>`<td class="${v<r?'good':v>r?'bad':''}">${v.toFixed(7)}</td>`;
function render(){let html='';const g=+get('g'),d=+get('d'),part=get('part'),other=get('f')==='other';for(const c of data){const fresh=!c.effects;if((part==='new'&&!fresh)||(part==='old'&&fresh))continue;
const keep=x=>(g<0||x.learner===g)&&(d<0||x.draw===c.bank.eval_seed+d),pair=fn=>c.meta.map((x,i)=>fn(x,c.training[i])).filter((_,i)=>g<0||i===g).join(' / ');let ref;
html+=`<section><h2>${fresh?'追試 ｜ ':''}${titles[c.case]}　<a href="matched-${c.case}.html" target="_blank" rel="noopener">実レンジ・差分</a></h2><p>学習 ${pair(x=>x.learner)}・${c.meta[0].steps}反復、継続先 ${c.bank.seed}、${c.bank.eval_boards}ボードずつ。相殺の2段階の変換は ${pair((x,t)=>((x.seconds+t.matched.seconds)*1000).toFixed(1))}ms。</p><div><table><tr><th>方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th></tr>`;
for(const [m,name] of Object.entries(names)){if(!c.paired[m])continue;const xs=c.paired[m].filter(keep),v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(xs.map(x=>(other&&i>=2?x.other:x)[k])));if(!ref)ref=v;html+=`<tr><td>${name}</td>`+v.map((x,i)=>cell(x,i===3?x:ref[i])).join('')+'</tr>'}html+='</table></div><p>全標本で未達の指標：'+Object.entries(c.fail).map(([k,v])=>names[k]+'＝'+(v.join('・')||'なし')).join(' ／ ')+'</p>';
html+='<details><summary>変更した量と相手側への影響</summary><p>総量差は全手番での最大値（コンボ）。後続は、以前の自分の判断で変化した手の構成を反映した値。本人・残りは1人あたりの逸脱の変化で、相手と価格を固定して本人だけ変えた分とそれ以外。追試は総量だけです。</p><div><table><tr><th>方式</th><th>残した変更量</th><th>無制約の差</th><th>その手番の差</th><th>後続込みの差</th>'+(fresh?'':'<th>本人</th><th>残り</th>')+'</tr>';
for(const m of Object.keys(c.fail)){const fmt=k=>pair((x,t)=>t[m][k].toPrecision(3));html+=`<tr><td>${names[m]}</td><td>${pair((x,t)=>(t[m].retained/t[m].proposed*100).toFixed(1)+'%')}</td><td>${fmt('before')}</td><td>${fmt('local')}</td><td>${fmt('drift')}</td>`;if(!fresh){const xs=c.effects[m].filter(keep).flatMap(x=>x.seats);html+=['own','rest'].map(k=>cell(avg(xs.map(x=>x[k])))).join('')}html+='</tr>'}html+='</table></div></details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.records),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
