"""Compare normal and simultaneous-reference HU learners, with the previous split control at equal counts."""
from argparse import ArgumentParser
import json
from pathlib import Path

from held_train import design,LIMITS,load,checksum


def bundle(records,public,c,depth):
    study,tag,modes=design(c,depth)
    files=[records/f'{tag}-train-{c}-{g}.json' for g in 'ab']
    training=list(map(load,files))
    panels={}
    for stage in ('clock','end'):
        saved=records/f'{tag}-{stage}-{c}.json'
        if not saved.exists():
            continue
        grade=load(saved)
        ref=records/f'paired-{stage}-{c}.json'
        if (grade['stage']!=stage or grade['source']!=checksum(ref) or grade['training']!=[checksum(f) for f in files] or
                set(grade['paired'])!=set(modes) or any(not (public/f'{study}-{c}-{g}-{stage}.html').is_file() for g in 'ab')):
            raise ValueError('mismatched prices, selection or viewer')
        panels[stage]=grade['paired']
        if stage=='end' and not depth:
            if not grade['reused'] or grade['paired']['normal']!=load(ref)['paired']['shared']:
                raise ValueError('endpoint control not identical')
            panels[stage]['separate']=load(ref)['paired']['separate']
    if not panels:
        raise ValueError('no completed prices')
    for g,t in zip('ab',training,strict=True):
        ref=records/f'paired-train-{c}-{g}.json'
        if t['reference']!=checksum(ref):
            raise ValueError('different earlier study')
        for r in t['runs'].values():
            r.pop('views')
        if not depth:
            t['runs']['separate']=load(ref)['runs']['separate']
            t['runs']['separate'].pop('signatures')
    return dict(training=training,panels=panels,study=study)


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HUの行動確率を共有</title>
<style>body{margin:auto;max-width:1120px;padding:15px;font:15px/1.55 system-ui;color:#143446}h1{font-size:1.45rem}h2{font-size:1.15rem;margin-bottom:.4em}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin:3px .8em 3px 0}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}small{color:#4c6172}label{white-space:nowrap}.pos{color:#aa441e}.neg{color:#087356}.normal{background:#f0f5f8}</style>
<a href="./">進捗と公開解</a><a href="study185.html">直前の更新の影響</a><a href="study186.html">別配りとの比較</a><span id="links"></span>
<h1>HUの両席が反復開始時の行動確率を共有する</h1>
<p>通常は後の席から直前の相手の更新が見えます。共有では先に学習する席が計算した確率を、後の席でもそのまま使います。PFは通常順で更新し、相手の到達やカードの分類は各手番で計算します。</p>
<label>木 <select id="game"></select></label><label>比較 <select id="stage"></select></label><label>混合手 <select id="cohort"><option>第三の学習</option><option>他方の通常学習</option></select></label><label>評価 <select id="draw"><option>2組平均</option><option>組1</option><option>組2</option></select></label><label>表示 <select id="view"><option>通常との差</option><option>実測値</option></select></label>
<p id="partition" hidden></p>
<h2>共通の継続戦略を使った独立評価（bb）</h2>
<div><table><thead><tr><th>学習・方式</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>符号付き</th></tr></thead><tbody id="quality"></tbody></table></div>
<small>通常との差では、符号付き以外は負で改善。符号付きは正がOpen有利。<span id="previous">別配りは同じ反復数でのみ参考表示し、PF自体は別配りの比較画面で確認できます。</span></small>
<h2>席ごとの逸脱（bb）</h2><div><table><thead id="heads"></thead><tbody id="seats"></tbody></table></div>
<h2>SB Openに対するBB（実測値）</h2><div><table><thead><tr><th>学習・方式</th><th>Call率</th><th>3bet率</th><th>独立 Call−Fold</th><th>学習全体</th><th>学習直近</th></tr></thead><tbody id="bb"></tbody></table></div>
<small>1,326コンボの平均、価格の単位はbb。学習中の価格は終了時にのみ記録。</small>
<h2>同じ時間枠に入る反復数・一時保持した行動確率</h2>
<div><table><thead><tr><th>学習・方式</th><th>枠内反復</th><th>枠内秒</th><th>次の反復</th><th>終了までの秒</th><th>再利用 / 保持</th><th>最大保持 MiB</th></tr></thead><tbody id="timing"></tbody></table></div>
<small>時間は最終passのみ。保持容量は各席の手番が終わった時点で次の席まで残すベクトルの容量合計の最大値。プロセス全体のメモリではありません。片方の席から見て相手の到達がなければ再利用せずに解放します。</small>
<script>const db=PAYLOAD,$=k=>document.getElementById(k),names={normal:'通常',single:'0〜1回のみ',reraised:'2回以上のみ',together:'全共有',separate:'別配り'},td=x=>`<td>${x}</td>`,number=(v,delta)=>`<td class="${!delta||v===0?'':v<0?'neg':'pos'}">${v.toFixed(6)}</td>`;
for(const c in db)$('game').add(new Option(c==='N3'?'3人60bb':'4人120bb Ante',c));
function init(){const d=db[$('game').value],t=d.training[0];$('stage').replaceChildren(...Object.keys(d.panels).map(k=>new Option(k==='clock'?`${t.limit}秒`:`${t.steps}回`,k)));show()}
function show(){const c=$('game').value,d=db[c],stage=$('stage').value,clock=stage==='clock',p=d.panels[stage],diff=!$('view').selectedIndex,cross=$('cohort').selectedIndex,j=$('draw').selectedIndex;
 $('links').innerHTML=d.training.map((r,i)=>`<a href="${d.study}-${c}-${'ab'[i]}-${stage}.html">${r.seed}：比較レンジ</a>`).join('');
 $('partition').hidden=!p.reraised;$('previous').hidden=!!p.reraised;
 if(p.reraised){const [a,b]=d.training[0].runs.reraised.scope;$('partition').textContent=`PFのレイズ回数でHU地点を分類。0〜1回は${a}地点、2回以上は${b}地点。選んだ側だけで確率を共有し、残りは通常通り。木や選択肢の削除はありません。`+(p.single?'':'4人は3人の時間比較で残った2回以上だけを追試。')}
 const seats=['BTN','SB','BB','CO'].slice(0,c==='N3'?3:4);$('heads').innerHTML='<tr><th>学習・方式</th>'+seats.map(s=>`<th>${s}</th>`).join('')+'</tr>';
 let qs='',gs='',bs='',ts='';
 for(const [i,t] of d.training.entries()){
  const at=(m,f)=>j?f(p[m][2*i+j-1]):(f(p[m][2*i])+f(p[m][2*i+1]))/2;
  for(const m in names){if(!p[m])continue;
   const r=t.runs[m],start=`<tr class="${m}"><td>${t.seed} ${names[m]}</td>`,field=(f,sign=false)=>number(at(m,f)-(diff?at('normal',f):0),diff&&!sign);
   if(m!=='separate')ts+=start+td(r.step)+[r.seconds,r.next_seconds,r.final].map(v=>td(v.toFixed(3))).join('')+td(`${r.used} / ${r.saved}`)+td((r.peak/2**20).toFixed(2))+'</tr>';
   bs+=start+r.bb[clock?0:1].slice(1).map(x=>td((100*x).toFixed(2)+'%')).join('')+number(at(m,v=>v.bb.call_fold),false)+['all','recent'].map(k=>td(clock?'—':r[k].call_fold.toFixed(6))).join('')+'</tr>';
   if(diff&&m==='normal')continue;
   qs+=start+field(v=>v.conv)+field(v=>v.held)+['absolute','bias','signed'].map(k=>field(v=>(cross?v.cross:v)[k],k==='signed')).join('')+'</tr>';
   gs+=start+seats.map((_,s)=>field(v=>v.gains[s])).join('')+'</tr>'
  }
 }
 $('quality').innerHTML=qs;$('seats').innerHTML=gs;$('bb').innerHTML=bs;$('timing').innerHTML=ts
}
$('game').onchange=init;for(const k of ['cohort','draw','view','stage'])$(k).onchange=show;init()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=LIMITS)
    p.add_argument('--depth',action='store_true')
    a=p.parse_args()
    data={c:bundle(a.records,a.out.parent,c,a.depth) for c in a.cases}
    a.out.write_text(PAGE.replace('PAYLOAD',json.dumps(data,allow_nan=False)),encoding='utf8')
