"""Synthesize the local experiment report from sync_report JSON, without any solution values."""
import argparse
import json
from pathlib import Path

PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>収束実験｜PF × Postflop</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:1200px;background:#0d1520;color:#dcebfa;font:15px/1.65 system-ui;padding:22px}
a,b{color:#70e3be}small,p{color:#b0c4d9}h1{font-size:24px;margin:6px 0}h2{font-size:17px}p{margin:8px 0}header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px}
select{font:inherit;color:inherit;padding:5px 9px;border:1px solid #57718a;border-radius:5px;background:#172638;max-width:100%}label{display:block;font-size:13px;color:#b6d2e8}nav{display:flex;flex-wrap:wrap;gap:14px;margin:18px 0}
.wrap{overflow:auto}table{border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap;width:100%}th,td{border-bottom:1px solid #324458;text-align:right;padding:7px 10px}th{color:#b5cbe1;font-size:13px}td:first-child,th:first-child{text-align:left;position:sticky;left:0;background:#0d1520}tbody tr:first-child td{color:#73e4bd;background:#162b36}td{font:14px/1.6 ui-monospace,monospace}tr:hover td{background:#22334a}aside{padding:13px 16px;background:#152335;border-left:3px solid #78b6f5;margin-top:12px}footer{margin-top:22px;border-top:1px solid #42546c;padding-top:12px}#remark{color:#f5c380}
</style><header><div><small>150bb　1 / 1 / BBA 1　5%・4点上限・切り上げ</small><h1>PFとPostflopの平均期間</h1></div><a href="sync34.html" target="_blank">3人のレンジを操作する ↗</a></header>
<p id="remark">検証用の縮小ゲームです。8人Large本番の解ではありません。ボード数とPostflopの抽象化を削減しています。</p>
<nav><label>学習履歴<br><select id="game"></select></label><label>行動ペア<br><select id="spot"></select></label><label>評価ボード<br><select id="board"><option value="-1">A・Bの平均</option><option value="0">標本 A</option><option value="1">標本 B</option></select></label></nav>
<div id="config"></div><div class="wrap"><table><thead id="head"></thead><tbody id="body"></tbody></table></div>
<p>先頭は累積PF × 累積HU。金額はbb、逸脱・Heldは1人あたり。符号は先の行動 − 後の行動。混合は両行動10〜90%。「—」は対象または測定なし。</p>
<aside id="explain"></aside>
<section id="paired" hidden><h2 id="contrast"></h2><div class="wrap"><table><thead id="pairedHead"></thead><tbody id="pairedBody"></tbody></table></div><p id="basis"></p></section>
<h2>同じ基準での読み方</h2><p>RFIの重みはコンボ数 × p × (1−p)。固定列は先頭の重みを他の戦略にも使用。中央値は各戦略の混合ハンドのみ。標本差は同一ハンドの |A−B| の固定加重平均で、標準誤差ではありません。その他はコンボ数 × 到達量 × p₁ × p₂。純粋逆転は確率100%の行動より他方が0.005bb以上良いクラス数。</p>
<p>「直近HU」は2人のPostflopの累積量を差し引いた戦略です。3人表を固定し、別行の「再計算」でのみ直近PFに合わせて解き直します。未訪問の行は通常の一様戦略。4人以上はcheckdownです。</p>
<footer><a href="./#worklog">計算状況と8人Largeの保存済みレンジ</a></footer>
<script>
const data=__DATA__, $=id=>document.getElementById(id);
const names={'3-acc':'3人・加速','3-base':'3人・標準','3-predict':'3人・予測','3-aligned':'3人・HU相手を平均','3-fixed':'3人・固定係数','3-priority':'3人・Regret配分','3-half':'3人・ボード半減','3-long':'3人・長期対照','4-acc':'4人・加速','4-predict':'4人・予測','4-base':'4人・標準','4-long':'4人・長期対照','six':'6人・短期','6-long':'6人・長期対照','rep-predict':'再試・予測','rep-acc':'再試・加速','rep-alternate':'再試・HU隔回','rep-fixed':'再試・固定係数','rep-priority':'再試・Regret配分','rep-long':'再試・時間固定の対照'};
names['3-dense']='3人・3人表を高密度化';
Object.assign(names,{complete4:'4人・未訪問行の補完',identity:'全期間の一致検査',frozen:'3人・固定表で再評価',dense:'3人・更新表で再評価'});
Object.assign(names,{'frozen4-late':'4人・56回の時間で比較（固定表）','dense4-late':'4人・56回の時間で比較（高密度表）','a4-late':'4人A・係数再利用を延長','b4-late':'4人B・係数再利用を延長'});
for(const g of ['a','b'])for(const [arm,t] of Object.entries({early:'16・序盤',more:'128・序盤',later:'16・継続',both:'128・継続'}))names[g+'-'+arm]=g.toUpperCase()+'：'+t;
for(const n of [3,4]){
 for(const g of ['a','b'])for(const arm of ['ref','planes'])names[g+n+'-'+arm]=`${n}人${g.toUpperCase()}・${arm==='ref'?'元の計算':'係数再利用'}`;
 for(const bank of ['dense','frozen'])names[bank+n]=`${n}人・再利用を${bank==='dense'?'高密度表':'固定表'}で採点`;
}
if(Object.keys(data).some(k=>k.endsWith('-handoff'))){
 document.querySelector('h1').textContent='第一passの引き継ぎと初期の割引';
 const link=document.querySelector('header a');
 for(const n of [3,4]){
  if(!data[`dense${n}-handoff`])continue;
  for(const g of ['a','b'])for(const [arm,label] of Object.entries({ref:'対照',carry:'引き継ぎ',forget:'初期割引',both:'併用'}))names[g+n+'-'+arm]=`${n}人${g.toUpperCase()}・${label}`;
  for(const bank of ['dense','frozen'])names[`${bank}${n}-handoff`]=`${n}人・独立採点（${bank==='dense'?'高密度表':'固定表'}）`;
  const a=link.cloneNode(false);a.href=`handoff${n}.html`;a.textContent=`${n}人のレンジを比較 ↗`;link.before(a);
 }
 link.remove();
}
const spotNames={rfi:'RFI − Fold','3bet_vs_fold':'3bet − Fold','call_vs_fold_vs_open':'Call − Fold（対Open）','3bet_vs_call':'3bet − Call','4bet_vs_fold':'4bet − Fold','call_vs_fold_vs_3bet':'Call − Fold（対3bet）','4bet_vs_call':'4bet − Call','sb_raise_vs_check':'SB Raise − Check','bb_raise_vs_check':'BB Raise − Check'};
const labels={'all-all':'累積 × 累積','recent-all':'直近 × 累積','all-recent':'累積 × 直近','recent-recent':'直近 × 直近','recent-refreshed':'直近同士＋3人再計算','adaptive-all':'適応 × 累積','stable-all':'振動抑制 × 累積'};
Object.assign(labels,{'complete-all':'補完 × 累積','complete-recent':'補完 × 直近','recent-complete':'直近 × 補完','all-complete':'累積 × 補完','complete-complete':'補完 × 補完'});
const pretty=name=>{if(labels[name])return labels[name];const [run,part]=name.split('/');return (names[run]||run)+'・'+({clock:'同時間',all:'累積',recent:'直近',complete:'補完',stable:'振動抑制',adaptive:'適応'}[part]||part)};
for(const k of Object.keys(data))$('game').add(new Option(names[k]||k,k));for(const [k,v] of Object.entries(spotNames))$('spot').add(new Option(v,k));
function render(){const c=data[$('game').value],p=$('spot').value,i=+$('board').value,rfi=p==='rfi',v=(a,n=4)=>a==null||a.some(x=>x==null)?'—':(i<0?(a[0]+a[1])/2:a[i]).toFixed(n);
$('config').textContent=`第一pass ${c.first}回 ／ 最終 ${c.steps}回${c.mode==='single'?'':' ／ 直近 '+c.window+'回'} ／ 学習 ${c.boards}枚 ／ 評価 ${c.eval_boards}枚 × 2 ／ 最終学習 ${c.time.seconds.toFixed(1)}秒`;
$('head').innerHTML='<tr>'+['PF × HU','逸脱','Held','符号','絶対差',...(rfi?['固定符号','固定絶対差','中央値','混合数','標本差']:['純粋逆転']),'対照TV'].map(x=>`<th>${x}</th>`).join('')+'</tr>';
$('body').innerHTML=Object.entries(c.scores).map(([key,s])=>{const m=rfi?s:s.other[p],d=c.distance[key]||c.distance[key.replace(/-all$/,'')];return '<tr>'+[pretty(key),v(s.conv),v(s.held),v(m.signed),v(m.absolute),...(rfi?[v(s.fixed_signed),v(s.fixed_absolute),v(s.median),s.mixed,v(s.fixed_board_delta)]:[v(m.pure_reversals,1)]),d?(100*d.tv).toFixed(2)+'%':'—'].map(x=>`<td>${x}</td>`).join('')+'</tr>'}).join('');
const info=[`先頭のRFI重みで測った学習時の符号：全期間 ${c.training.all_ev.toFixed(4)}、末尾${c.window}回 ${c.training.recent_ev.toFixed(4)}bb。`];
if(c.compare.length)info.push('他の試行から持ち込んだPFも、この対照のHU・3人表・評価ボードで採点。TVは基準PFの到達で重み付けした戦略差で、正しさの判定ではありません。');
if(c.clock)info.push(`時間比較は最終pass ${c.clock.budget}秒までの ${c.clock.step}回。別の対照で採点しています。`);
if(c.hu_coverage.recent){const coverage=key=>(100*c.hu_coverage[key][0]/c.hu_coverage[key][1]).toFixed(1);info.push(`HUの未訪問行：累積 ${coverage('all')}%、直近 ${coverage('recent')}%。実際の到達確率ではありません。`);}
if(c.dense)info.push('3人表は16フロップ、学習4万、各値256標本。48回ごとに更新。');
if(c.complete)info.push('補完：直近窓で合計がゼロの行だけ、全期間の観測値を使用。全期間でも未訪問なら一様のまま。');
if(c.table_experiment||c.case==='dense'||c.case==='frozen')info.push('A・Bは別の学習seed。16・128は各クラスの標本数。序盤は16回まで、継続は64回まで、8回おきに3人表を更新。同時間は最終passの18秒時点。');
if(c.cohorts?.all){const a=c.cohorts.all;info.push(`固定重みには直近で全く開かなくなった${c.cohorts.never_opens?.classes||0}クラスも含みます。累積で10〜90%の${a.classes}クラスだけで、両標本のEVを平均してから絶対値を取ると、累積${a.abs_before.toFixed(4)}→直近同士${a.abs_after.toFixed(4)}bb。`);}
$('explain').textContent=info.join(' ');
$('paired').hidden=!rfi||!c.audit;
if(!$('paired').hidden){
 const tab=c.audit, result=[], metrics=x=>v(x.map(y=>y.absolute));
 let columns;
 if(tab.cohorts){
  $('contrast').textContent='累積時に混合した手と、直近で開かなくなった手';
  columns=['PF × HU','元の混合数','元の混合｜絶対差','直近で開かない数','開かない手｜絶対差','開く手｜絶対差'];
  for(const [key,x] of Object.entries(tab.cohorts))result.push([pretty(key),x[0].mixed.count,metrics(x.map(y=>y.mixed)),x[0].inactive?.count||0,x[0].inactive?metrics(x.map(y=>y.inactive)):'—',metrics(x.map(y=>y.live))]);
  $('basis').textContent='累積時の手と重みを固定。各標本で絶対値を取ってから平均。全く開かない手の価格には、実際には使わない継続戦略が影響します。';
 }else if(c.case.endsWith('-handoff')){
  $('contrast').textContent='同じ時間・同じ混合ハンドで比較';
  columns=['PF','秒','反復','混合数','逸脱/人','最大席','絶対差','符号','席別偏り','他seedの集合｜絶対差'];
  for(const [key,x] of Object.entries(tab)){
   const b=x.boards,m=k=>v(b.map(r=>r[k]));
   result.push([pretty(key),x.budget,x.steps,x.classes,m('conv'),v(b.map(r=>Math.max(...Object.values(r.gains)))),m('absolute'),m('signed'),m('seat_bias'),metrics(b.map(r=>r.initial))]);
  }
  $('basis').textContent='最終passのみ同時間。学習A・Bそれぞれの対照でOpen 10〜90%の手と重みを固定。末列はもう一方の学習の対照で同じ判定。席別偏りは各席の符号付き平均の絶対値を重み付け。引き継ぎは8回で解消し、初期割引は32回で通常に戻します。';
 }else if(c.case.endsWith('4-late')){
  $('contrast').textContent='56回分の時間で比較｜同じRFI判断とCOの逸脱';
  columns=['PF','秒','反復','混合数','逸脱/人','CO逸脱','絶対差','符号','席別偏り','最初の集合の絶対差'];
  for(const [key,x] of Object.entries(tab)){
   const b=x.boards,m=k=>v(b.map(r=>r[k]));
   result.push([pretty(key),x.budget.toFixed(2),x.steps,x.classes,m('conv'),v(b.map(r=>r.gains[3])),m('absolute'),m('signed'),m('seat_bias'),metrics(b.map(r=>r.initial))]);
  }
  $('basis').textContent='各学習seedで元の56回が完了した時間を上限に採点。混合と重みは元の56回で固定し、末列だけ17秒時点の集合と重みを維持。対照TVの基準は各seedの56回。';
 }else if(tab.paired){
  $('contrast').textContent='同じ学習時間で比較｜元の計算と係数の再利用';
  columns=['PF','反復','混合数','逸脱/人','Held','絶対差','符号','席別偏り','2パスの秒'];
  for(const [key,x] of Object.entries(tab.paired)){
   const b=x.boards,m=k=>v(b.map(r=>r[k]));
   result.push([pretty(key),x.steps,x.classes,m('conv'),m('held'),m('absolute'),m('signed'),m('seat_bias'),x.seconds.toFixed(2)]);
  }
  $('basis').textContent=`最終pass ${tab.limit}秒。学習A・Bごとに元の計算で10〜90%混合したハンドと重みを固定。席別偏りは各席の符号付き平均を絶対値にしてから合算した加重平均。秒は同一反復数での両pass合計。`;
 }else{
  $('contrast').textContent='同じ混合ハンドで3人表を比較';
  columns=['PF','固定したクラス数','絶対差','符号','うちOpen 0%','PF逸脱'];
  for(const [key,x] of Object.entries(tab))result.push([pretty(key),x.classes,metrics(x.boards),v(x.boards.map(y=>y.signed)),x.boards[0].inactive,v(c.scores[key].conv)]);
  $('basis').textContent='A・Bそれぞれで、16標本・序盤の対照が10〜90%で開いたハンドと重みを固定。時間固定と反復固定を分けて比較します。';
 }
 $('pairedHead').innerHTML='<tr>'+columns.map(x=>`<th>${x}</th>`).join('')+'</tr>';
 $('pairedBody').innerHTML=result.map(row=>'<tr>'+row.map(x=>`<td>${x}</td>`).join('')+'</tr>').join('');
}}
for(const id of ['game','board','spot'])$(id).onchange=render;render();
</script></html>'''


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('output',type=Path)
    ap.add_argument('reports',type=Path,nargs='+')
    args=ap.parse_args()
    data={}
    for f in args.reports:
        batch=json.loads(f.read_text(encoding='utf-8'))
        cohorts=f.with_name(f.stem+'-cohorts.json')
        if cohorts.is_file():
            for case,values in json.loads(cohorts.read_text(encoding='utf-8')).items():
                batch[case]['cohorts']=values
        checked=f.with_name(f.stem+'-checked.json')
        if checked.is_file():
            audit=json.loads(checked.read_text(encoding='utf-8'))
            for case,rec in batch.items():
                rec['audit']=audit.get(case,audit.get('matched',{}).get(case))
                if case in ('dense3','dense4','frozen3','frozen4'):
                    paired={}
                    for arm,policy in rec['compare']:
                        g,kind=arm.split('-')
                        pair=audit[g]
                        i=('ref','planes').index(kind)
                        paired[arm+'/'+policy]=dict(steps=pair['clock_steps'][i],classes=sum(pair['classes'].values()),
                                                    seconds=pair['two_pass_seconds'][i],boards=pair['scores'][case][i])
                    rec['audit']=dict(paired=paired,limit=batch[arm]['clock']['budget'])
        if shared:=data.keys() & batch.keys():
            raise ValueError(f'duplicate study labels: {sorted(shared)}; publish separate pages')
        data.update(batch)
    payload=json.dumps(data,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    tmp=args.output.with_suffix('.part')
    tmp.write_text(PAGE.replace('__DATA__',payload),encoding='utf-8')
    tmp.replace(args.output)


if __name__=='__main__':
    main()
