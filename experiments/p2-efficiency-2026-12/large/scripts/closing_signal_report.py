"""Present the blind-response trial alongside all four paired controls."""
from argparse import ArgumentParser
import json
from pathlib import Path

from screen import checksum


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BBの応答｜総量と手の構成</title>
<style>body{font:15px/1.6 system-ui;color:#1c3949;max-width:1120px;margin:auto;padding:16px}a{color:#096983;margin-right:16px}h1{font-size:1.5em}h2{border-top:1px solid #bcd1d7;font-size:1.24em;padding-top:14px}select{font:inherit;padding:3px 6px;margin:4px 9px 4px 2px;max-width:100%}.scroll{overflow:auto;margin:12px 0}table{white-space:nowrap;border-collapse:collapse;width:100%;font-size:14px;text-align:right;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;border-bottom:1px solid #dbe6e9}th,td:first-child{background:#edf5f6}th:first-child,td:first-child{position:sticky;left:0;text-align:left}tr:hover td{background:#fff4dd}strong{color:#035e60}</style>
<a href="./">進捗</a><a href="rfi-fit.html">前回の価格分解</a><a href="solution-large.html">8人の公開解</a>
<h1>BBの応答を直すと、全体の逸脱も減るか</h1>
<p>単独Openに対するBB最初の判断だけを変更。3bet率は手ごとに固定しました。全体はNashConv/人、Heldは別の配りに対する逸脱/人。正の増減は悪化です。混合手の価格はOpen−Fold、偏りは席ごとの符号平均の絶対値を加重平均。固定手は10〜90%混合で、重みはコンボ数×Open率×Fold率。単位bb。</p>
<label>固定手<select id="group"><option value="own">元の学習</option><option value="other">他方の学習</option></select></label><label>配り<select id="draw"><option value="-1">両組</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<div id="score"></div><p>各行は6学習のうち通常より低下した数です。異なる人数・予算を混ぜて差額の平均だけで判定しません。3人100bbのみ通常ブラインドでSBの初手も含みます。全員合計の変化はBBの変化と他席の変化の和です。</p>
<label>方式<select id="variant"></select></label><div id="compare"></div>
<p>最終後悔：Fold率×Call率÷両者の和だけ、割引後の後悔が大きい側へ移動。直近も同意：最後の1/4の累積後悔差も同方向の手だけ。総量のみ：最終後悔と同じ純増減を、手別の方向を使わず混合度に比例して配分。構成のみ：両者の差の半分を使い、各行動のコンボ総量を維持。カード除去後の到達量を保つ操作ではありません。</p>
<h2>学習と別の継続戦略で採点</h2><label>学習<select id="study"></select></label><a id="ranges">5戦略の実レンジ</a><p id="key"></p><div id="trial"></div><div id="moves"></div>
<p>移動は全1,326コンボに占める割合。組み替え時間はPython配列の計算部分のみで、記録・検証・読書き・採点は含みません。直近も同意だけは通常の最終状態以外に直近の後悔差が必要です。</p>
<h2>出発点｜各1,024枚で見た応答の損失</h2><p>3人150bbの通常戦略に対する診断。行動ごとの列は、その判断に到達したときに最良の選択肢に替えられた額の内訳です。最後の3列は3betを保ち、FoldとCallの全量を学習指標の勧める側へ集中した仮の利得。正が改善。価格を固定した一手の試算で、上の戦略の再採点結果とは区別します。</p><div id="source"></div>
<script>
const {cases,diagnostic}=DATA,names={U:'3人150bb',A:'4人150bb',B:'3人100bb'},labels={base:'通常',last:'最終後悔',agree:'直近も同意',volume:'総量のみ',composition:'構成のみ'},modes=Object.keys(labels).slice(1),fields=['conv','held','bb','others','absolute','bias','signed'],columns=['NC/人','Held/人','BB','他席合計','固定絶対差','偏り','符号平均'],get=id=>document.getElementById(id),avg=a=>a.reduce((s,x)=>s+x,0)/a.length,fmt=x=>x.toFixed(6),pct=x=>(100*x).toFixed(3)+'%',title=r=>names[r.code]+'・'+r.seed;
const table=(id,h,b)=>get(id).innerHTML='<div class="scroll"><table><thead><tr>'+h.map(k=>`<th>${k}</th>`).join('')+'</tr></thead><tbody>'+b.map(r=>'<tr>'+r.map(y=>`<td>${y}</td>`).join('')+'</tr>').join('')+'</tbody></table></div>';
get('variant').replaceChildren(...modes.map(k=>new Option(labels[k],k)));get('study').replaceChildren(...cases.map((r,i)=>new Option(title(r),i)));
function show(){const mode=get('variant').value,g=get('group').value,j=+get('draw').value,one=(r,k,f)=>avg(r.scores[k].filter((v,i)=>j<0||j===i).map(t=>f==='others'?t.gains.reduce((s,x,i)=>i===2?s:s+x,0):t[f]??t[g][f])),diff=(r,k,f)=>one(r,k,f)-one(r,'base',f);
 table('score',['低下した学習数',...columns.slice(0,-1)],modes.map(k=>[labels[k],...fields.slice(0,-1).map(f=>cases.filter(r=>diff(r,k,f)<0).length+' / '+cases.length)]));
 table('compare',['通常からの変化',...columns],cases.map(r=>[title(r),...fields.map(f=>fmt(diff(r,mode,f)))]));
 const r=cases[+get('study').value],c=r.changes[mode];get('key').textContent=`学習 ${c.steps}回、最終パス ${c.train.toFixed(2)}秒、継続先 ${r.bank}、各${r.boards}枚。配り ${r.scores.base.map(t=>t.draw).join(' / ')}。`;get('ranges').href=`closing-${r.seed}.html`;
 table('trial',['方式',...columns,'Open優位','計算 μs'],Object.keys(labels).map(k=>[labels[k],...fields.map(f=>fmt(one(r,k,f))),r.scores[k].filter((v,i)=>j<0||i===j).map(t=>`${t[g].plus}/${t[g].count}`).join(' ・ '),k==='base'?'—':(1e6*r.changes[k].kernel).toFixed(1)]));
 const line=path=>path.map(x=>x==='fold'?'Fold':x.replace('raise-to:','R').replace('call:','C')).join(' → ');
 table('moves',[labels[mode]+'：BBまで','元のCall','増やした量','減らした量','変更後Call'],c.moved.map(x=>[line(x.path),...[x.call,x.add,x.remove,x.call+x.add-x.remove].map(pct)]));
 table('source',['学習・経路','Fold損','Call損','Raise損','全期間','直近','割引後'],diagnostic.map(d=>[d.seed+'・'+line(d.path),...[...d.lost,d.signal.all_regret,d.signal.recent_regret,d.signal.dcfr].map(fmt)]));}
document.addEventListener('change',show);show();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    proof=json.loads((a.records/'closing-signal.json').read_bytes())
    if len(proof['cases'])!=6 or proof['source']!=checksum(a.records/'rfi-fit.json'):
        raise ValueError('wrong controls')
    for r in proof['cases']:
        if len(r['scores'])!=5 or not (a.public/f"closing-{r['seed']}.html").is_file():
            raise ValueError('missing strategy comparison')
    (a.public/'closing-signal.html').write_text(PAGE.replace('DATA',json.dumps(proof,separators=(',',':'),allow_nan=False)),encoding='utf8')
