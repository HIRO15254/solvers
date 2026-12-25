"""Publish the primary cohort alongside independently selected hands. No solver calls."""
from argparse import ArgumentParser
import json
from pathlib import Path
from screen import checksum


PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RFI混合手｜回帰補正の影響</title>
<style>body{font:15px/1.65 system-ui;color:#183644;max-width:1140px;margin:auto;padding:18px}h1{font-size:1.5em}h2{font-size:1.23em;border-top:1px solid #cfdee3;padding-top:12px}a{color:#086d80;margin-right:16px}p{margin:.6em 0}select{font:inherit;padding:4px;margin:3px 8px 3px 0;max-width:100%}div.scroll{overflow:auto;margin:10px 0}table{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;font-size:14px;width:100%}td,th{border-bottom:1px solid #d9e5e7;text-align:right;padding:5px 9px}th,td:first-child{background:#eef6f7}td:first-child,th:first-child{text-align:left;position:sticky;left:0}strong{color:#036559}.flip{background:#ffeddb}small{color:#405f6b}tr:hover td{background:#f4f8e9}</style>
<nav><a href="./">進捗</a><a href="audit201-findings.html#rake">精算の検査</a><a href="solution-large.html">8人公開レンジ</a><a href="#individual">ハンド別</a></nav>
<h1>RFIの混合手は、回帰補正でどれだけ動くか</h1>
<p>同じPF・HU・3人表・配りに対し、表示のための推定式だけを変えました。価格はOpen−Fold、単位はbb。<strong>価格の変化は戦略の改善ではありません。</strong> 8人Largeと同じ1,024枚を使ったのは3人の検査で、8人の再採点ではありません。</p>
<label>固定手 <select id="pick"><option value="own">採点するPFの10〜90%混合</option><option value="other">もう一方の学習の10〜90%混合</option></select></label>
<label>回帰の推定式 <select id="fit"><option value="current">現行の分散判定</option><option value="anchor">既知平均を1点追加</option></select></label>
<p>「なし」は追加の回帰だけを外し、チェックダウンの係数を1に固定。手の重みはコンボ数×Open率×Fold率。移動幅は各手の価格変化の絶対値平均。反転はOpen優位かどうかが変わった手×配りの件数で、独立標本数ではありません。</p>
<h2>1,024枚で残る偏り｜3人150bb</h2><div id="large"></div>
<p>2つの学習は同じ継続先、同じ2組の採点ボードを使用。48枚の4組を、別に採点した1,024枚2組の「なし」の平均に対して比較しました。二乗差はbb²で、照合先の標本誤差も含みます。</p><div id="compare"></div>
<h2>同じ手で、どちらのPFが価格を動かしたか</h2>
<p>3人150bb・1,024枚2組。左がBTN、右がSB・BBの学習番号です。固定手を変えず、BTNの全判断とブラインド2席の全判断を別々に交換。最後の2列は交換順を両通り試し、各段階での変化を平均した値です。最上部の固定手切替には依存しません。</p>
<div id="cross"></div><a href="rfi-cross.html">4通りの実レンジを重ねる</a>
<details><summary>各組み合わせの逸脱とハンド別の寄与</summary><div id="policy"></div><div id="contrib"></div></details>
<h2>人数・ルール・枚数を変えるとどうなるか</h2><div id="summary"></div>
<p>各行は学習ごと、配りごとに同じ重み。3人100bbは通常ブラインドでSBも含み、他はAnteあり。右端は「あり」の二乗差から「なし」の二乗差を引いた値で、負なら別標本の価格に近づきました。比較先は3・4人では別の2組、6人8枚では24枚2組、6人24枚と3人1,024枚では他方の1組。枚数間で標本は異なります。</p>
<h2 id="individual">同じ手・同じ配りで比較</h2>
<label>学習と評価 <select id="trial"></select></label><label>表示 <select id="filter"><option value="all">全固定手</option><option value="flip">符号反転あり</option></select></label><a id="ranges">この木の実レンジ</a>
<p id="detail"></p><div id="metrics"></div><p><small>NashConvとHeldは1人あたり。Heldは片方の標本で決めた応答を反対側で測るため、負にもなります。照合差は独立な「なし」との二乗差。選択損の変化はOpenかFoldかの判断を入れ替え、別標本の「なし」で測った値です。いずれも小さいほど良好です。</small></p>
<p>2組のどちらかで移動幅の大きい手から順に表示。背景色はその配りでの符号反転。</p><div id="hands"></div>
<script>
const rows=DATA, names={U:'3人150bb',B:'3人100bb',A:'4人150bb',G:'6人150bb'},get=k=>document.getElementById(k),fmt=x=>x.toFixed(5),avg=xs=>xs.reduce((a,b)=>a+b,0)/xs.length;
const table=(id,h,body)=>get(id).innerHTML='<div class="scroll"><table><thead><tr>'+h.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+body.map(r=>'<tr>'+r.map(x=>`<td${Array.isArray(x)?' class="flip"':''}>${x}</td>`).join('')+'</tr>').join('')+'</tbody></table></div>';
const label=r=>`${names[r.code]} ・ ${r.boards}枚`, options=rows.map((r,i)=>new Option(`${label(r)} ｜ ${r.seed} ｜ ${r.draws.join(' / ')}`,i));get('trial').replaceChildren(...options);get('trial').value=rows.findIndex(r=>r.boards===1024&&r.seed===857);
function render(){const pick=get('pick').value,m=get('fit').value,f=r=>r[pick],pair=r=>[f(r).scores.unit,f(r).scores[m]],hi=rows.filter(r=>r.boards===1024);
 table('large',['学習','固定手','なし 平均','あり 平均','移動幅','反転','なし Open優位','あり Open優位'],hi.map(r=>{const [u,c]=pair(r),n=f(r).hands.length;return [r.seed,n,fmt(u.signed),fmt(c.signed),fmt(c.delta),`${c.flips}/${2*n}`,u.plus.join(' ・ '),c.plus.join(' ・ ')]}));
 table('compare',['学習','48枚 移動幅','1,024枚 移動幅','48枚 なし二乗差','48枚 あり二乗差'],hi.map(r=>{const low=rows.filter(t=>t.seed===r.seed&&t.code===r.code&&t.boards===48);return [r.seed,fmt(avg(low.map(t=>pair(t)[1].delta))),fmt(pair(r)[1].delta),...['unit',m].map(k=>fmt(avg(low.map(t=>f(t).high[k].mse.unit))))]}));
 table('summary',['条件','なし 平均','あり 平均','移動幅','反転','なし 絶対差','あり 絶対差','二乗差の変化'],Array.from(new Set(rows.map(label)),l=>{const group=rows.filter(r=>label(r)===l),v=group.map(pair),col=(i,k)=>fmt(avg(v.map(t=>t[i][k])));return [l,col(0,'signed'),col(1,'signed'),col(1,'delta'),v.reduce((s,x)=>s+x[1].flips,0)+' / '+group.reduce((s,t)=>s+2*f(t).hands.length,0),col(0,'absolute'),col(1,'absolute'),fmt(avg(v.map(([u,c])=>c.mse.unit-u.mse.unit)))]}));
 const cross=CROSS, groups=Object.entries(cross.groups).map(([k,v])=>[k,v[m]]);
 const effect=v=>[...v.values,v.hero,v.blinds].map(fmt);
 table('cross',['固定元',...cross.order,'BTN分','SB・BB分'],groups.map(([k,v])=>[k+'・'+v.hands.length+'手',...effect(v)]));
 table('policy',['BTN / SB・BB','NashConv','Held','10手 絶対差','14手 絶対差'],cross.order.map((label,j)=>[label,fmt(groups[0][1].conv[j]),fmt(groups[0][1].held[j]),...groups.map(([k,v])=>fmt(v.absolute[j]))]));
 table('contrib',['固定元・手',...cross.order,'BTN分','SB・BB分'],groups.flatMap(([k,v])=>v.hands.map(h=>[k+'・'+h.hand,...effect(h)])));
 const r=rows[+get('trial').value];get('ranges').href=`deep-${r.code}.html`;get('detail').textContent=`学習 ${r.seed}、継続先 ${r.bank}。固定 ${f(r).hands.length}手。別標本 ${r.targets.map(z=>z.join('・')).join(' / ')}。`;
 table('metrics',['推定式','NashConv','Held','絶対差','符号平均','照合差','選択損の変化'],pair(r).map((s,i)=>[i?'あり':'なし',...[s.conv,s.held,s.absolute,s.signed,s.mse.unit,s.decision].map(fmt)]));
 const hands=f(r).hands.map(h=>{const u=h.values.unit,c=h.values[m],flip=j=>(u[j]>0)!=(c[j]>0),d=j=>c[j]-u[j];return {moved:Math.max(Math.abs(d(0)),Math.abs(d(1))),flip:flip(0)||flip(1),cells:[h.seat+' '+h.hand,...[0,1].flatMap(j=>[fmt(u[j]),flip(j)?[fmt(c[j])]:fmt(c[j]),fmt(d(j)),fmt(h.labels.unit[j])])]}}).filter(t=>get('filter').value==='all'||t.flip).sort((a,b)=>b.moved-a.moved);
 table('hands',['席・手',...r.draws.flatMap(d=>[d+' なし','あり','変化','別標本'])],hands.map(t=>t.cells));if(!hands.length)get('hands').textContent='反転なし';}
document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('result',type=Path)
    p.add_argument('public',type=Path)
    a=p.parse_args()
    rows=json.loads(a.result.read_bytes())
    if len(rows)!=18 or {r['seed'] for r in rows if r['boards']==1024}!={853,857}:
        raise ValueError('incomplete price pairs')
    for r in rows:
        if not (a.public/f"deep-{r['code']}.html").is_file():
            raise ValueError('missing interactive range')
    cross=json.loads(a.result.with_name('rfi-fit-cross.json').read_bytes())
    if cross['source']!=checksum(a.result) or not (a.public/'rfi-cross.html').is_file():
        raise ValueError('missing or unmatched cross')
    html=PAGE.replace('DATA',json.dumps(rows,separators=(',',':'),allow_nan=False))
    (a.public/'rfi-fit.html').write_text(html.replace('CROSS',json.dumps(cross,separators=(',',':'),allow_nan=False)),encoding='utf8')
