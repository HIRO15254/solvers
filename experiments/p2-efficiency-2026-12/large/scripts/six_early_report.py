"""Report six-player RFI diagnostic and paired evaluations for learner 1603 only."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from ordered_train import load
from screen import checksum


def check(root):
    older=root/'six-effect.json'
    x=load(root/'six-early.json')
    old=load(older)
    if (x['reference']!=checksum(older) or x['trial']['eval_boards']!=24 or x['trial']['eval_seed']!=71400 or
            any(x['trial'][k]!=old['bank'][k] for k in ('threads','binary','seed')) or
            any(v!=x['trial']['sha256'][k] for k,v in old['bank']['sha256'].items() if k!='input.toml')):
        raise ValueError('different bank')
    for op in x['openings']:
        hands=op['hands']
        summary=op['summary']
        pick=[t for t in hands if t['open']<.1 and min(t['base'])>0]
        if (len({t['hand'] for t in hands})!=169 or len(pick)!=summary['selected'] or
                sum(h['tail_positive'] and not h['next'] for h in pick)!=summary['locked'] or
                sum(h['weight'] for h in hands)!=1326):
            raise ValueError('hand set mismatch')
    for k,p in x['paired'].items():
        for method in x['summary']:
            for name,n in x['summary'][method][k].items():
                fn={'worst':max,'outside':sum}.get(name,mean)
                if n!=fn(r[method][name] for r in p):
                    raise ValueError('different estimator summary')
    x['old']={k:old['data'][0][m] for k,m in [('base','all'),('both','both')]}
    return x


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>6人・ボードを増やした再評価</title>
<style>body{max-width:1130px;margin:auto;padding:14px;color:#143850;font:15px/1.5 system-ui}a{color:#005c86}h1{font-size:1.48rem}h2{font-size:1.15rem;margin:15px 0 5px}p{margin:7px 0}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{text-align:right;border-bottom:1px solid #d6e2e8;padding:4px 6px}td:first-child,th:first-child{text-align:left}thead{position:sticky;top:0}th{background:#ecf4f8}select{font:inherit;padding:3px}label{display:inline-block;margin:4px 10px 5px 0}#detail{max-height:400px}.neg{color:#962f12}.pos{color:#006454}</style>
<a href="./">進捗とLarge</a>　<a href="study113.html">8ボード×2学習</a>　<a target="_blank" rel="noopener" href="six-combined-a.html">実レンジと差分</a>
<h1>6人での再評価と、序盤の席でOpenを見送る手</h1>
<p>学習1603・32反復の同じPF。継続先1623も固定。各8ボードの69000／69001と各24ボードの71400／71401を比較します。枚数だけでなく採点seedも異なります。</p>
<label>採点式 <select id="m"><option value="current">現行条件</option><option value="anchor">既知平均1点</option><option value="unit">傾き1</option><option value="lab">旧研究版</option></select></label>
<label>組 <select id="d"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><div id="scores"></div>
<p>単位bb。NashConvとHeldは1人あたり。絶対差・符号と席別の偏りは通常で10〜90%混合する手を固定。900bb超は絶対行動EVが卓上の全チップを超えた件数です。</p>
<h2>混合手の外側：通常では10%未満だが両組でOpen優位</h2>
<div id="op"></div><p>手別は現行条件の各24ボード、両組で固定。「次」は最終の割引後の後悔から求めた次回の学習戦略。初回だけは、最初の一様戦略以外で一度もOpenせず、直後の本人の応答が一様のままのクラス数。「該当」は見出しの手、そのうち直近8反復の累積後悔の差がOpen側で次が純粋Foldの手を「逆行」とします。採点後に選んだ診断対象で、採用判定の固定手とは異なります。</p>
<label>席 <select id="s"><option value="3">UTG</option><option value="4">HJ</option><option value="5">CO</option><option value="0">BTN</option></select></label>
<label>対象 <select id="f"><option value="pick">該当</option><option value="locked">該当かつ逆行</option><option value="cold">初回だけ</option><option value="fixed">通常で10〜90%</option><option value="all">全て</option></select></label>
<label>比較 <select id="p"><option value="base">通常</option><option value="both">併用</option></select></label>
<label>順序 <select id="order"><option value="loss">Openを見送った額</option><option value="ev">独立EV</option><option value="freq">Open率</option></select></label>
<p id="count"></p><div id="detail"></div><p>学習の全期間・直近8回の列は学習時のOpen−Foldで、評価組とは相手も継続先も異なります。見送り額は通常のOpen率で重み付けした2組平均の正の部分。座席までの他人の到達・カード除去を含まず、NashConvではありません。</p>
<script>const x=DATA,el=k=>document.getElementById(k),v=k=>el(k).value,seat=['BTN','SB','BB','UTG','HJ','CO'],avg=a=>a.reduce((u,b)=>u+b,0)/a.length,pct=x=>(100*x).toFixed(3)+'%',cell=a=>`<td class="${a<0?'neg':'pos'}">${a.toFixed(5)}</td>`,table=(h,b)=>'<table><thead><tr>'+h.split('/').map(q=>`<th>${q}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function show(){let html='';for(const [key,n] of [['old',8],['paired',24]])for(const [m,title] of [['base','通常'],['both','併用']]){const a=x[key][m].filter((r,i)=>+v('d')<0||i===+v('d')).map(r=>r[v('m')]);html+=`<tr><td>${n}枚</td><td>${title}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>`<td>${avg(a.map(t=>t[k])).toFixed(6)}</td>`).join('')+`<td>${a.reduce((q,r)=>q+r.outside,0)}</td></tr>`}el('scores').innerHTML=table('組あたり/方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り/900bb超',html);
html='';for(const {summary:t} of x.openings)html+=`<tr><td>${seat[t.seat]}</td><td>${pct(t.initial)}</td><td>${pct(t.opening)}</td><td>${pct(t.next)}</td><td>${t.one}</td><td>${t.selected}</td><td>${t.locked}</td><td>${t.stable}</td></tr>`;el('op').innerHTML=table('席/第一pass/通常/次/初回だけ/該当/逆行/該当で併用も両組正',html);
const rows=[];for(const t of x.openings.find(o=>o.summary.seat===+v('s')).hands){const pick=t.open<.1&&Math.min(...t.base)>0,p=t[v('p')];if(!({all:true,cold:t.one,fixed:t.open>=.1&&t.open<=.9,pick,locked:pick&&t.tail_positive&&!t.next})[v('f')])continue;const loss=t.weight*(1-t.open)*Math.max(0,avg(p))/1326;rows.push({loss,ev:avg(p),freq:t.open,html:`<tr><td>${t.hand}</td><td>${pct(t.initial)}</td><td>${pct(t.open)}</td><td>${pct(t.next)}</td><td>${t.one?'初回だけ':'再訪'}</td>${cell(t.all)}${cell(t.tail)}${cell(p[0])}${cell(p[1])}<td>${loss.toFixed(6)}</td></tr>`})}rows.sort((a,b)=>b[v('order')]-a[v('order')]);el('count').innerText=rows.length+'件';el('detail').innerHTML=table('手/第一pass/通常/次/Open後/学習全体/末尾8/独立1/独立2/見送り額',rows.map(r=>r.html).join(''));el('detail').scrollTop=0}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(check(args.root),separators=(',',':'),allow_nan=False)),encoding='utf-8')
