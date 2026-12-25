"""Show only completed samples; connect matched-time and matched-iteration PF viewers to their own price rows."""
from argparse import ArgumentParser
import json
from pathlib import Path

from paired_train import MODES,LIMITS,checksum,load


def bundle(records,public,c):
    files=[records/f'paired-train-{c}-{g}.json' for g in 'ab']
    training=list(map(load,files))
    quality={}
    for stage in ('clock','end'):
        path=records/f'paired-{stage}-{c}.json'
        if not path.exists():
            continue
        grade=load(path)
        if (grade['stage']!=stage or grade['training']!=[checksum(f) for f in files] or set(grade['paired'])!=set(MODES) or
                any(not (public/f'study186-{c}-{g}-{stage}.html').is_file() for g in 'ab')):
            raise ValueError('mismatched grade or missing PF viewer')
        quality[stage]=dict(panel=grade['paired'],draw=grade['bank']['eval_seed'],boards=grade['bank']['eval_boards'])
    if not quality:
        raise ValueError('no completed grade')
    for t in training:
        for v in t['runs'].values():
            v.pop('signatures')
        t.pop('proof')
    return dict(training=training,quality=quality)


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>同じ配り・半分別・全て別</title>
<style>body{margin:auto;max-width:1140px;padding:15px;font:15px/1.55 system-ui;color:#183949}h1{font-size:1.45rem}h2{font-size:1.14rem;margin-bottom:.4em}a{margin-right:1em;color:#116088}select{font:inherit;color:inherit;padding:.25em;margin:3px .8em 3px 0}div{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;line-height:1.45;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d2dfe8}th{background:#ebf3f7}th:first-child,td:first-child{text-align:left}small{color:#4c6172}label{white-space:nowrap}.pos{color:#aa441e}.neg{color:#087356}tr.shared{background:#f1f6f9}</style>
<a href="./">進捗と公開解</a><a href="study185.html">同じ配りが価格に与えた影響</a><span id="links"></span>
<h1>HUで後から学習する席のボードを分ける</h1>
<p>最終passでHUの先に学習する席は通常の配り。後の席は同じ配り、奇数番だけ別の配り、全て別の配りで比較。2席それぞれの枚数、PF・HUのサイズ、評価用の継続戦略は共通です。</p>
<label>木 <select id="game"></select></label><label>予算 <select id="stage"></select></label><label>混合手 <select id="cohort"><option>第三の学習</option><option>他方の通常学習</option></select></label><label>配り <select id="draw"></select></label><label>表示 <select id="view"><option>通常との差</option><option>実測値</option></select></label>
<h2 id="title"></h2><div><table><thead><tr><th>学習・別配り</th><th>NC/席</th><th>Held/席</th><th>固定絶対差</th><th>席別偏り</th><th>符号付き</th></tr></thead><tbody id="quality"></tbody></table></div>
<small>差は負が改善。符号付きは正がOpen有利、負がFold有利。偏りは席ごとに符号付き平均の絶対値を取り加重平均。NCはNashConv、Heldは配りの半分で選んだ応答を残りで採点した逸脱です。</small>
<h2>席別の逸脱（bb）</h2><div><table><thead id="seats"></thead><tbody id="gains"></tbody></table></div>
<h2>SB OpenへのBB（実測値、Call − Fold、bb）</h2><div><table><thead><tr><th>学習・別配り</th><th>実際のCall率</th><th>独立評価</th><th>学習全体</th><th>学習の直近</th></tr></thead><tbody id="bb"></tbody></table></div>
<small>1,326コンボ平均。独立評価は選んだ時点の価格。学習中の価格は終了時だけ記録しており、途中の時間枠とは比較しません。3betの選択肢もあるため、正でも全てCallがよいという意味ではありません。</small>
<h2>最終passの計算時間（秒）</h2><div><table><thead><tr><th>学習・別配り</th><th>変更枚数/席</th><th>枠内反復</th><th>枠内秒</th><th>次の反復</th><th>最終pass全体</th><th>うち配り準備</th></tr></thead><tbody id="timing"></tbody></table></div>
<small>第一passと評価・出力は別枠。時間を超えて同じ回数まで実行し両方の時点を保存。別の配りを作る費用を含みます。8人Largeでの測定ではありません。</small>
<script>const db=PAYLOAD,$=k=>document.getElementById(k),names={shared:'なし',half:'半分',separate:'全部'},cell=x=>`<td>${x}</td>`,fmt=x=>x.toFixed(6),cells=(a,diff=false)=>a.map((x,i)=>`<td class="${!diff||i===4||x===0?'':x>0?'pos':'neg'}">${fmt(x)}</td>`).join('');
for(const c in db)$('game').add(new Option(c==='N3'?'3人60bb':'4人120bb Ante',c));
function init(){const d=db[$('game').value],t=d.training[0];$('stage').replaceChildren(...Object.keys(d.quality).map(k=>new Option(k==='clock'?`${t.limit}秒`:`${t.steps}回`,k)));const draw=d.quality[$('stage').value].draw;$('draw').replaceChildren(new Option('2組平均'),new Option(draw),new Option(draw+1));show()}
function show(){const c=$('game').value,d=db[c],stage=$('stage').value,clock=stage==='clock',q=d.quality[stage],p=q.panel,raw=$('view').selectedIndex,other=$('cohort').selectedIndex,draw=$('draw').selectedIndex;
 $('links').innerHTML=d.training.map((v,i)=>`<a href="study186-${c}-${'ab'[i]}-${stage}.html">${v.seed}：比較レンジ</a>`).join('');
 $('title').innerText=`独立評価（1組${q.boards}枚、bb）`;
 const seats=['BTN','SB','BB','CO'].slice(0,c==='N3'?3:4);$('seats').innerHTML='<tr><th>学習・別配り</th>'+seats.map(s=>`<th>${s}</th>`).join('')+'</tr>';
 let metrics='',gains='',bb='',time='';
 for(const [i,t] of d.training.entries()){
  const at=(m,fn)=>draw?fn(p[m][2*i+draw-1]):(fn(p[m][2*i])+fn(p[m][2*i+1]))/2;
  for(const m in names){const r=t.runs[m],start=`<tr class="${m}"><td>${t.seed} ${names[m]}</td>`,value=fn=>at(m,fn)-(raw?0:at('shared',fn));
   time+=start+cell(`${r.boards}/${t.boards}`)+cell(r.step)+[r.seconds,r.next_seconds,r.final,r.prep].map(x=>cell(x.toFixed(3))).join('')+'</tr>';
   bb+=start+cell((r.bb[clock?0:1][1]*100).toFixed(2)+'%')+cell(fmt(at(m,s=>s.bb.call_fold)))+['all','recent'].map(k=>cell(clock?'—':fmt(r[k].call_fold))).join('')+'</tr>';
   if(!raw&&m==='shared')continue;
   metrics+=start+cells([value(x=>x.conv),value(x=>x.held),...['absolute','bias','signed'].map(k=>value(x=>(other?x.cross:x)[k]))],!raw)+'</tr>';
   gains+=start+cells(seats.map((s,k)=>value(x=>x.gains[k])),!raw)+'</tr>'
  }
 }
 $('quality').innerHTML=metrics;$('gains').innerHTML=gains;$('bb').innerHTML=bb;$('timing').innerHTML=time
}
$('game').onchange=init;for(const k of ['draw','stage','view','cohort'])$(k).onchange=show;init()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=LIMITS)
    a=p.parse_args()
    data={c:bundle(a.records,a.out.parent,c) for c in a.cases}
    a.out.write_text(HTML.replace('PAYLOAD',json.dumps(data,allow_nan=False)),encoding='utf8')
