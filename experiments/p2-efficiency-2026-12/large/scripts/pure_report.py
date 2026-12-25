"""Pair solver and board seeds across opening sizes. Do not mix the six-seat estimators."""
from argparse import ArgumentParser
from dataclasses import asdict
import json
from pathlib import Path

from ordered_report import validate
from ordered_train import load
from pure_transfer import CASES,DRAWS,ESTIMATORS
from screen import checksum
from transfer_game import GAMES,OPEN_PAIRS
from transfer_report import check


def collect(root):
    panels={}
    for c in CASES:
        d=load(root/f'pure-transfer-{c}.json')
        path=root/f'transfer-{c}.json'
        old=load(path)
        bank=d['bank']
        seed=DRAWS[OPEN_PAIRS.get(c,c)]
        training=d['training']
        if (d['case']!=c or d['source']!=checksum(path) or d['game']!=asdict(GAMES[c]) or bank['eval_seed']!=seed or
                bank['seed']!=old['bank']['seed'] or bank['sha256']['input.toml']!=old['bank']['config'] or
                len(training)!=(1 if c=='G' else 2) or len({bank['seed'],*(t['seed'] for t in training)})!=1+len(training)):
            raise ValueError('unexpected tree or seed')
        files=[]
        for row,x in zip(training,old['training'][:len(training)],strict=True):
            meta=row['meta']
            if (row['seed']!=x['training']['seed'] or row['steps']!=x['training']['steps'] or meta['source']!=x['mass']['before'] or
                    meta['local']>1e-10 or not 0<meta['retained']<=meta['proposed'] or not 0<meta['changed']<=meta['rows']):
                raise ValueError('changed source or invalid balancing')
            if c!='G':
                files.append(meta['source'])
            files.append(meta['after'])
        if files!=bank['profiles']:
            raise ValueError('wrong scored policies')
        if c=='G':
            control=root/'anchor-G.json'
            r=load(control)
            if (d['recycled']!=checksum(control) or any(bank[k]!=r['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards')) or
                    d['other_seed']!=old['training'][1]['training']['seed'] or [x['draw'] for x in d['draws']]!=[seed,seed+1]):
                raise ValueError('unmatched six-way evidence')
            for x in d['draws']:
                ctrl,=[v for v in r['results'] if v['profile']=='all' and v['draw']==x['draw']]
                for m in ESTIMATORS:
                    if any(v!=ctrl['estimates'][m][k] for k,v in x['paired'][m]['all'].items()):
                        raise ValueError('changed original fit')
        else:
            validate(d,seed)
            if d['fail']!=check(d,'pure') or bank['eval_boards']!=24:
                raise ValueError('wrong assessment')
            if c in OPEN_PAIRS:
                ref=panels[OPEN_PAIRS[c]]
                if (d['game']['opening']==ref['game']['opening'] or {**d['game'],'opening':ref['game']['opening']}!=ref['game'] or
                        any(bank[k]!=ref['bank'][k] for k in ('binary','threads','eval_seed','eval_boards','seed')) or
                        any((x['seed'],x['steps'])!=(y['seed'],y['steps']) for x,y in zip(training,ref['training'],strict=True))):
                    raise ValueError('unmatched opening pair')
            print(c,d['fail'],100*(1-d['summary']['pure']['conv']/d['summary']['all']['conv']))
        panels[c]=d
    return panels


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Open額を変えた比較と6人の検算</title>
<style>body{margin:auto;max-width:1100px;padding:15px;font:15px/1.5 system-ui;color:#18394a}a{color:#075e90}h1{font-size:1.45rem}h2{font-size:1.17rem}p{margin:8px 0}select{font:inherit;padding:3px}label{display:inline-block;margin:4px 16px 4px 0}div{overflow:auto}section{border-top:1px solid #b6cacf;margin-top:15px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d9e2e5}th{background:#eef6f8}th:first-child,td:first-child{text-align:left}.up{color:#973315}.down{color:#0f6753}small{font-size:.92rem}</style>
<a href="./">進捗とLarge</a>　<a href="study105.html">選択方法と前回の結果</a>
<h1>別のOpen額・6人でも正が1つの補正は効くか</h1>
<p>本人の再行動時に、正の後悔が1つだけ残る手を相殺。重みは4倍のまま。3人は同じペア内でOpen額以外のルールと学習・採点の乱数指定を揃えました。各条件で元の混合手と重みを固定します。Open額を変えた木どうしで混合手は共通ではありません。</p>
<label>対象 <select id="phase"><option value="all">全条件</option><option value="three">3人</option><option value="six">6人</option></select></label>
<label>3人の学習 <select id="g"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="d"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="f"><option value="same">本人の元</option><option value="other">別学習の元</option></select></label>
<p>単位bb。NashConvとHeldは1人あたり。固定絶対差はOpen−Foldの絶対値、偏りは席別の符号付き平均の絶対値。補正後に下がった項目は緑、上がった項目は赤（符号を除く）。</p><main></main>
<script>const data=DATA,get=id=>document.getElementById(id).value,avg=x=>x.reduce((a,b)=>a+b)/x.length;
const head=extra=>'<div><table><tr><th>条件・方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th>'+extra+'</tr>';
function show(){const g=+get('g'),j=+get('d'),other=get('f')==='other',phase=get('phase');let html='';const row=(name,source,six)=>{let ref,out='';for(const key of ['all','pure']){const xs=source(key),v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(xs.map(x=>!other||i<2?x[k]:six?x['other_'+(k==='absolute'?'abs':k)]:x.other[k])));if(!ref)ref=v;out+=`<tr><td>${name}・${key==='all'?'元':'補正'}</td>`+v.map((a,i)=>`<td class="${!Number.isFinite(a)||a===ref[i]||i===3?'':a<ref[i]?'down':'up'}">${Number.isFinite(a)?a.toFixed(7):'—'}</td>`).join('')+(six?`<td>${xs.reduce((s,x)=>s+x.outside,0)}</td><td>${Math.max(...xs.map(x=>x.worst)).toFixed(2)}</td>`:'')+'</tr>'}return out};
if(phase!=='six')for(const pair of [['J','B'],['F','K'],['H','L'],['I']]){const c=data[pair[0]],t=c.game;html+=`<section><h2>3人 ${t.stack}bb ｜ SB・BBの3bet ${t.sb3}・${t.bb3}bb、ベット ${t.bet}% ${t.ante?'・Anteあり':''}</h2><p>学習 ${c.training.filter((_,i)=>g<0||g===i).map(x=>x.seed).join(' / ')}、継続先 ${c.bank.seed}、各24ボード。</p>`+head('');let links=[];for(const k of pair){const x=data[k],label=x.game.opening/x.game.bb+'bb';html+=row(label,m=>x.paired[m].filter(r=>(g<0||g===r.learner)&&(j<0||x.bank.eval_seed+j===r.draw)),false);links.push(`<a target="_blank" rel="noopener" href="pure-${k}.html">${label} 実レンジ</a>　全組で未達：${x.fail.join('・')||'なし'}`)}html+='</table></div><p>'+links.join('<br>')+'</p></section>'}
if(phase!=='three'){const x=data.G;html+=`<section><h2>6人150bb ｜ 3bb Open、1/1/1</h2><p>学習1603のみ・32反復、継続先1623、各8ボード。元の価格は以前の検算から再利用。<a target="_blank" rel="noopener" href="pure-G.html">6人の実レンジ</a></p><p>同じ学習とボードで採点式だけを替えた結果です。900bbを超える行動EVの件数と最大絶対値を併記。別学習の符号平均は元の記録になく、表示しません。</p>`+head('<th>900bb超</th><th>最大絶対値</th>');for(const [m,name] of [['current','現行条件'],['anchor','既知平均1点'],['unit','傾き1'],['lab','旧研究版']])html+=row(name,k=>x.draws.filter((_,i)=>j<0||j===i).map(y=>y.paired[m][k]),true);html+='</table></div></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.records),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
