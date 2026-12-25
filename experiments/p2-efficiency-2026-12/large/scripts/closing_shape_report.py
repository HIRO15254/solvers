"""Show the trade-off between stability and exploitability with equal BB movement."""
from argparse import ArgumentParser
import json
from pathlib import Path


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BB防御のランク維持</title><style>
body{max-width:1120px;margin:auto;padding:18px;font:15px/1.62 system-ui;color:#17384b}h1{font-size:1.55em}h2{font-size:1.2em;padding-top:12px;border-top:1px solid #cee0e5}a{color:#016671;margin-right:16px}select{font:inherit;padding:4px;margin:4px;max-width:100%}div{overflow:auto;margin:10px 0}table{border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums;text-align:right;width:100%;white-space:nowrap}td,th{padding:5px 8px;border-bottom:1px solid #d6e5e7}td:first-child,th:first-child{position:sticky;left:0;text-align:left}th,td:first-child{background:#ebf4f6}tr:hover td{background:#fff3dc}strong{color:#005c55}</style>
<nav><a href="./">進捗</a><a href="closing-transfer.html">元の併用</a><a href="closing-support.html">偏りの内訳</a><a href="solution-large.html">8人の公開レンジ</a></nav>
<h1>BBのCallに使うカードをどこまで保つか</h1>
<p><strong>ランクを維持するとOpen価格の変動は小さくなりますが、同量の単純縮小よりNCが改善したのは1/6。</strong> 変化を抑えることとゼロに近づけることは別です。8人には未適用。</p>
<p>3人60bb・100bbと4人120bb、各2学習。本人のT回または独立学習の10〜90%混合手と重みを固定しました。各方式でPFを差し替え、それぞれ同じ独立の継続先①・配りで全席を再評価しました。</p>
<label>固定手<select id="pick"><option value="own">本人T回</option><option value="old">別学習①</option></select></label>
<label>配り<select id="draw"><option value="both">2組平均</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<h2>BB構成変更の上乗せ効果</h2><div id="summary"></div>
<p>「既存」は先取り・後続補正・配分を組み合わせた150の戦略。「構成」はそこにBBのFoldとCallを交換する補正を加えたもの。ランク維持と同量縮小も既存を出発点とします。各列は既存からの変化の6学習平均、単位bb。価格移動は配りごとの符号平均の変化に絶対値を取ってから平均。偏りは席別の符号平均に絶対値を取って集約した指標です。</p>
<h2>ランク維持との差</h2><label>ランク維持から引く戦略<select id="against"></select></label><div id="delta"></div>
<p>負の値は減少。符号平均は正方向ならOpen寄りです。選択損は固定手のOpenとFoldのうち高い方を常に選ぶと取り戻せる額で、全体の逸脱ではありません。</p>
<h2>各戦略の成績とレンジ</h2><label>学習<select id="trial"></select></label> <a id="range">5戦略の実レンジ</a><p id="text"></p><div id="panel"></div>
<h2>同量の検算と手札2枚を除いた影響</h2><div id="block"></div><p>移動はCallを増やすコンボ数で、減らす数も同じです。ランク維持と同量縮小は各判断で同じ数を動かします。ランク維持ではランク別枚数・ペア・スーテッドの総量も維持します。手札の除去後は169クラスごとに残る1,225コンボでのBBのCall率変化を計算し、絶対値最大をポイントで表示。他席のFoldによる条件付けは含みません。</p>
<script>
const data=DATA,names={extra:'追加1回',full:'既存',joint:'構成',scaled:'同量縮小',shape:'ランク維持'},trees={N3:'3人60bb',F:'3人100bb',N4:'4人120bb'},title=r=>trees[r.code]+'・'+r.seed,get=k=>document.getElementById(k),fmt=x=>x.toFixed(6),mean=a=>a.reduce((x,y)=>x+y,0)/a.length,keys=['conv','held','bb','absolute','bias','signed','loss'],labels=['NC/人','Held/人','BB','固定絶対差','偏り','符号平均','選択損'];
function table(id,h,b){get(id).innerHTML='<table><thead><tr>'+h.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+b.map(r=>'<tr>'+r.map(y=>`<td>${y}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
get('against').replaceChildren(...['scaled','joint','full','extra'].map(k=>new Option(names[k],k)));get('trial').replaceChildren(...data.map(r=>new Option(title(r),r.seed)));get('trial').value='1503';
function show(){const h=get('pick').value,sel=get('draw').value,draws=r=>r.draws.filter((x,i)=>sel==='both'||i===+sel),value=(r,k,f)=>mean(draws(r).map(({arms:a})=>a[k][f]??a[k][h][f])),diff=(r,k,b,f)=>value(r,k,f)-value(r,b,f),against=get('against').value;
 table('summary',['BB補正',...labels,'価格移動'],['joint','scaled','shape'].map(k=>[names[k],...keys.map(f=>fmt(mean(data.map(r=>diff(r,k,'full',f))))),fmt(mean(data.flatMap(r=>draws(r).map(({arms:a})=>Math.abs(a[k][h].signed-a.full[h].signed)))))]));
 table('delta',['学習',...labels],data.map(r=>[title(r),...keys.map(f=>fmt(diff(r,'shape',against,f)))]));
 const r=data.find(r=>r.seed===+get('trial').value);get('range').href=`shape206-${r.seed}.html`;get('text').textContent=`各${r.boards}枚、配り ${draws(r).map(x=>x.draw).join(' / ')}。配列計算は合計 ${(r.stats.reduce((x,s)=>x+s.elapsed,0)*1000).toFixed(3)} ms（2案の算出、読出し・保存・検算・採点は別）。`;
 table('panel',['戦略',...labels],Object.entries(names).map(([k,l])=>[l,...keys.map(f=>fmt(value(r,k,f)))]));
 table('block',['BBまでの行動','構成の移動','両案の移動','ランク維持の最大変化','同量縮小の最大変化'],r.stats.map(s=>[s.path.map(x=>x==='fold'?'Fold':'Open').join(' → '),fmt(s.reference),fmt(s.transfer),fmt(s.maxBlocker*100),fmt(s.controlBlocker*100)]));}
document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    data=json.loads(a.source.read_bytes())
    if len(data)!=6 or any(not (a.public/f"shape206-{r['seed']}.html").is_file() for r in data):
        raise ValueError('missing export')
    (a.public/'closing-shape.html').write_text(PAGE.replace('DATA',json.dumps(data,separators=(',',':'),allow_nan=False)),encoding='utf8')
