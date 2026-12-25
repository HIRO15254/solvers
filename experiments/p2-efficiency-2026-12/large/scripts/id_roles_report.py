"""Show verified replacement paths, the four-way experiment and tree-linked range viewers."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from id_roles import load,checksum,decompose
from id_roles_grade import MODES,FIELDS


def collect(a):
    out={}
    for c in ('N3','N4'):
        bank=a.records/f'id-grades-{c}.json'
        grades=load(bank) if bank.exists() else None
        for i,g in enumerate('ab'):
            source=a.records/f'id-roles-{c}-{g}.json'
            if not source.exists():
                continue
            panel=load(source)
            root=a.study/'study194'/c/g
            if checksum(root/'roles/trial.json')!=panel['trial']:
                raise ValueError('role trial changed')
            hands=load(root/'roles/roles.json')
            entries={}
            for h in hands:
                entries[h['seat']+' '+h['hand']]=[decompose({int(m):mean(v) if j is None else v[j] for m,v in h['ev'].items()}) for j in (None,0,1)]
            out[c+g]=dict(meta=panel['meta'],groups=panel['groups'],hands=entries)
            if grades:
                if not (a.output.parent/f'range194-{c}-{g}.html').is_file():
                    raise ValueError('missing viewer')
                rows={}
                for name in MODES:
                    x=[r for r in grades['paired'][name] if r['learner']==i]
                    if [r['draw'] for r in x]!=[grades['bank']['eval_seed']+j for j in (0,1)]:
                        raise ValueError('missing draw')
                    def score(r):
                        def nonblind(v):
                            seats=[x for p,x in v['seat'].items() if p not in ('1','2')]
                            mass=sum(x['weight'] for x in seats)
                            return [sum(x['weight']*f(x) for x in seats)/mass for f in
                                    (lambda x:x['absolute'],lambda x:x['signed'],lambda x:abs(x['signed']))]
                        return ([r[k] for k in FIELDS[:2]]+nonblind(r)+nonblind(r['cross'])+
                                [r[k] for k in FIELDS[2:]]+[r['cross'][k] for k in FIELDS[2:]])
                    vals=list(map(score,x))
                    rows[name]=[[mean(v) for v in zip(*vals)],*vals]
                out[c+g].update(scores=rows,native=grades['native'][g],boards=grades['bank']['eval_boards'])
    defense=load(a.records/'id-large-defense.json')
    if defense['source']!=checksum(a.records/'id-persistence.json'):
        raise ValueError('changed Large cohort')
    return dict(panels=out,defense=defense)


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RFI混合手：誰の戦略でEVが動くか</title>
<style>body{font:15px/1.6 system-ui,sans-serif;color:#173844;max-width:1080px;margin:1.3rem auto;padding:0 16px}a{color:#006978}h1{font-size:1.35rem}h2{font-size:1.08rem;margin-bottom:6px}label{display:inline-block;margin:4px 14px 4px 0}select{font:inherit;color:inherit;padding:2px}section{overflow:auto}table{border-collapse:collapse;white-space:nowrap;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:right;padding:5px 9px;border-bottom:1px solid #dde7ec}td:first-child,th:first-child{text-align:left}th{background:#ecf4f8}tr:first-child td{background:#eff8f5}small{display:block;color:#445961;margin-top:6px}p{margin:8px 0}.hot{color:#9c401f}.cold{color:#00608c}#range{font-weight:bold}</style>
<nav><a href="index.html">進捗</a>　<a href="study193.html">学習と表示の違い・8人の混合手</a>　<a href="solution-large.html">8人の公開解</a></nav>
<h1>RFI混合手：誰の戦略でOpenとFoldのEVが動くか</h1>
<p>3人60bbと4人120bbの短期検証。8人Largeの解は変更していません。単位はbb、正はOpen有利です。</p>
<details><summary>8人Large：直近2区間でも混合した手に対する両ブラインドの応答</summary>
<p>3点Open後、他の席が全て降りてSBまで回った場合。本人の2枚を除いた50枚から、SBとBBに重複なく一様に配る。先に降りた席のカードの偏りは含めない。OpenのEVの再計算ではありません。</p>
<label>席・手 <select id="defense"></select></label><a href="blind-block-1000.html">8人の区間レンジ</a>
<section><table><thead><tr><th>区間（%）</th><th>両方Fold</th><th>SB Fold・BB Call</th><th>SB Fold・BB Raise</th><th>SB Call</th><th>SB Raise</th></tr></thead><tbody id="blinds"></tbody></table></section>
<p id="delta"></p><small>SBが参加した場合はその時点で集計終了。各行の合計が100%。両方Foldの変化を、SB・BBの交換順2通りの平均で分けています。</small></details>
<label>学習 <select id="game"></select></label><label>評価 <select id="draw"><option>2組平均</option><option>組1</option><option>組2</option></select></label><a id="range">4方式のレンジを比較</a>
<h2>更新直前のHUを維持し、PFだけを累積平均に交換</h2>
<label>集計 <select id="seat"></select></label><label>個別 <select id="hand"></select></label><p id="note"></p>
<section><table><thead><tr><th>比較</th><th>直前</th><th>Fold補正更新</th><th>本人Open率</th><th>本人の後続</th><th>SB・BB</th><th>他の席</th><th>交換後</th></tr></thead><tbody id="parts"></tbody></table></section>
<small>中間5列は変化量。まず反復開始時から固定のFold済みカードの重みを現戦略で更新。続く4項は左右の順で交換した結果の平均で、相互作用の分け方は一意ではありません。本人のOpen率を替えると、HUで手札を分類する基準も変わり得ます。3人の「他の席」は該当なし。表示用の回帰補正は使っていません。</small>
<article id="grades"><h2>別に学習した共通のHU・3人用の表で採点</h2><p id="bank"></p>
<label>固定手の選び方 <select id="cohort"><option>非ブラインド・別学習</option><option>非ブラインド・反対の学習</option><option>従来集計・別学習</option><option>従来集計・反対の学習</option></select></label>
<small>3人の従来集計にはSBがFoldできる場合の単独Openも含みます。4人はSBチェック可のため、どちらもBTN・CO。NCとHeldは常に全席です。</small>
<section><table><thead><tr><th>方式</th><th>NC / 席</th><th>Held / 席</th><th>絶対差</th><th>符号付き</th><th>席別偏り</th></tr></thead><tbody id="quality"></tbody></table></section>
<small>各配りで集計してから平均。絶対差は各手の絶対値の平均、席別偏りは各席の符号付き平均の絶対値を加重平均。NCはNashConv、Heldは応答の選択と利得計算に異なる配りを使用。</small>
<h2>各学習自身のHUで測った直近と表示（上の採点とは別）</h2><section><table><thead><tr><th>方式</th><th>第二pass 秒</th><th>直近平均</th><th>表示平均</th><th>表示絶対差</th><th>手別の乖離</th></tr></thead><tbody id="local"></tbody></table></section>
<small>通常版の最終混合手を共通使用。ここは常に2組の表示価格を手別に平均し、乖離は直近学習との差の絶対値。平均補正は学習後に適用し、同じ学習時間を掲載。学習時間に評価と保存・補正は含めません。同反復数であり、同秒数の比較ではありません。</small>
<p id="counts"></p></article><script>
const {panels:db,defense}=DATA,$=id=>document.getElementById(id),opt=(v,l)=>new Option(l,v),label=['通常','平均補正','席別配り','両方'],num=x=>x.toFixed(5),tr=(k,vals,col=false)=>'<tr><td>'+k+'</td>'+vals.map((x,i)=>'<td class="'+(col&&i>0&&i<6?(x>0?'hot':'cold'):'')+'">'+num(x)+'</td>').join('')+'</tr>';
const choices={total:defense.groups.total,...defense.groups};for(const h of defense.hands)choices[h.seat+' '+h.hand]={full:h.fullDefense,early:h.earlyDefense,late:h.lateDefense,sb:h.sbDelta,bb:h.bbDelta};
for(const k of Object.keys(choices))$('defense').add(opt(k,k==='total'?'全席':k));
function blinds(){const x=choices[$('defense').value],pc=v=>(100*v).toFixed(3);
 $('blinds').innerHTML=['full','early','late'].map((k,i)=>tr(['累積1,000回','801〜900回','901〜1,000回'][i],Object.values(x[k]).map(y=>y*100))).join('');
 $('delta').innerText=(x.n?`${x.n}組のうち${x.less}組で両方Foldが低下。`:'')+`直近100回 − 累積：${pc(x.late.fold-x.full.fold)}ポイント（SB ${pc(x.sb)}、BB ${pc(x.bb)}）。`}
$('defense').onchange=blinds;blinds();
for(const [k,t] of Object.entries(db))$('game').add(opt(k,t.meta.seats+'人 '+k[2].toUpperCase()+'・'+t.meta.steps+'回'));
function render(){const k=$('game').value,t=db[k],d=$('draw').selectedIndex,s=$('seat').value,h=$('hand').value,G=t.groups[s],z=G.values[d],r=z.signed,v=t.hands[h],p=(l,x,f=Object.values(x.parts))=>tr(l,[x.current,...f,x.average],true);
 $('parts').innerHTML=p('平均差',r)+p('本人から交換',r,r.first)+p('相手から交換',r,r.last)+p('絶対差平均',z.absolute)+p(h,v[d]);$('note').innerText=G.n+'組の席と手を固定。最後の'+t.meta.window+'回。学習seed '+t.meta.seed+'、評価は各'+t.meta.eval_boards+'枚。';
 $('range').hidden=$('grades').hidden=!t.scores;if(!t.scores)return;
 $('range').href='range194-'+k.slice(0,2)+'-'+k[2]+'.html';$('bank').innerText='各'+t.boards+'枚。方式間で同じ混合手、重み、配りを使用。上の席・個別手による絞り込みは適用しません。';
 $('quality').innerHTML=Object.values(t.scores).map((a,i)=>{const x=a[d],j=2+3*$('cohort').selectedIndex;return tr(label[i],[...x.slice(0,2),...x.slice(j,j+3)])}).join('');
 $('local').innerHTML=Object.values(t.native).map((x,i)=>tr(label[i],[x.seconds,x.tail.signed,x.display.signed,x.display.absolute,x.paired.absolute])).join('');const [no,skip,move]=t.native.native.rows;$('counts').innerText=`通常学習の平均補正：3区間のいずれかで未訪問 ${no}行、移動なし ${skip}行、同じ方向に動いたため調整 ${move}行。`}
function seat(){const t=db[$('game').value];$('hand').replaceChildren(...Object.keys(t.hands).filter(k=>$('seat').value==='total'||k.startsWith($('seat').value+' ')).map(k=>opt(k,k)));render()}
function game(){const t=db[$('game').value];$('seat').replaceChildren(...Object.keys(t.groups).map(k=>opt(k,k==='total'?'全席':k)));seat()}
$('game').onchange=game;$('seat').onchange=seat;for(const k of ['draw','hand','cohort'])$(k).onchange=render;game();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records','output'):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    data=collect(a)
    if not data['panels']:
        raise ValueError('no completed panels')
    a.output.write_text(PAGE.replace('DATA',json.dumps(data,allow_nan=False,separators=(',',':'))),encoding='utf8')
