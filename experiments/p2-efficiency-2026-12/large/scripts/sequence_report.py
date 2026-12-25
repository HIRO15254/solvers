"""Publish complete matched training results. No simulation output is estimated here."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_report import validate
from ordered_train import load
from screen import checksum
from sequence_run import BUDGET, FRESH, GAMES_COMPARE, modes
from transfer_report import check


def collect(root):
    studies=[]
    for code,game in GAMES_COMPARE.items():
        training=None
        for tag in ('base','dense'):
            path=root/f'sequence-{code}-{tag}.json'
            if not path.exists():
                continue
            result=load(path)
            bank=result['bank']
            if result['code']!=code or result['tag']!=tag or tuple(result['paired'])!=modes(code):
                raise ValueError('wrong result')
            if code=='A2':
                initial=next(x for x in studies if x['code']=='A' and x['tag']=='dense')
                if (tag!='dense' or bank['eval_seed']!=65020
                        or any(bank[k]!=initial['bank'][k] for k in ('binary','sha256','seed','eval_boards','threads'))
                        or any(x['binary']!=initial['training'][0]['binary'] for x in result['training'])):
                    raise ValueError('unmatched replication')
            elif tag=='dense' and (code!='A' or result['training']!=training):
                raise ValueError('mismatched second continuation')
            training=result['training']
            if len(training)!=2 or len({bank['seed'],*(x['seed'] for x in training)})!=3 or training[0]['binary']!=training[1]['binary']:
                raise ValueError('unpaired learners or bank')
            if code in FRESH and tuple(r['seed'] for r in training)!=FRESH[code]:
                raise ValueError('not the new learners')
            profiles=[]
            for i,t in enumerate(training):
                if t['budget']!=BUDGET[code] or tuple(t['runs'])!=modes(code)[::1-2*i]:
                    raise ValueError('wrong budget or ordering')
                for mode in modes(code):
                    r=t['runs'][mode]
                    q=r['correction']
                    if not (r['seconds']<=t['budget']<r['next_seconds'] and 0<r['step']<t['steps']):
                        raise ValueError('budget not bracketed')
                    if not (0<=q['max_error']<=1.e-9 and min(q['seconds'],q['python'])>0 and q['returns']>0):
                        raise ValueError('unverified realization reconstruction')
                    if q['marked']!=([q['returns']] if mode=='later' else []):
                        raise ValueError('wrong scope')
                    if r['used']!=r['seconds']+(0 if mode=='all' else q['seconds']):
                        raise ValueError('missing correction time')
                    profiles.append((r if mode=='all' else q)['strategy'])
            if profiles!=bank['profiles']:
                raise ValueError('wrong profiles')
            validate(result,bank['eval_seed'])
            for name in modes(code)[1:]:
                reasons=check(result,name)
                if any(t['runs'][name]['used']>t['budget'] for t in training):
                    reasons.append('時間超過')
                if result['fail'][name]!=reasons:
                    raise ValueError('stale acceptance decision')
            blind=root/f'sequence-blind-{code}.json'
            if tag=='dense' and blind.exists():
                swap=load(blind)
                if (swap['code']!=code or swap['source']!=checksum(path) or swap['nodes']<=0
                        or any(swap['bank'][k]!=bank[k] for k in ('binary','sha256','eval_seed','eval_boards','threads'))):
                    raise ValueError('different BB swap environment')
                for group in ('paired','summary'):
                    swap[group]['all']=result[group]['all']
                validate(swap,bank['eval_seed'])
                for ref,e in zip(result['paired']['all'],swap['effects'],strict=True):
                    i=2*e['learner']+e['draw']-bank['eval_seed']
                    if (e['draw'],e['learner'])!=(ref['draw'],ref['learner']):
                        raise ValueError('different BB draws')
                    a,b,c,d=e['seats']
                    if (swap['checks']!=32 or swap['max_error']>1e-6
                            or abs(a['gain']+e['own']+e['repricing']+e['opponents']-d['gain'])>1e-10
                            or abs(e['own']+sum(e['fixed']['2'])/2)>1e-10
                            or abs(e['opponents']-((c['gain']-a['gain'])+(d['gain']-b['gain']))/2)>1e-10
                            or [s['gain'] for s in e['seats']]!=[ref['gains']['2'],swap['paired']['only'][i]['gains']['2'],
                                swap['paired']['rest'][i]['gains']['2'],result['paired']['centered'][i]['gains']['2']]):
                        raise ValueError('inconsistent BB effects')
                result['blind']={'nodes':swap['nodes'],'effects':swap['effects']}
            contrast=root/'sequence-steps-D.json'
            if code=='D' and contrast.is_file():
                extra=load(contrast)
                if (extra['source']!=checksum(path) or extra['paired']['all']!=result['paired']['all']
                        or any(extra['bank'][k]!=bank[k] for k in ('sha256','binary','eval_seed','eval_boards'))):
                    raise ValueError('unmatched step contrast')
                validate(extra,bank['eval_seed'])
                result['steps']=extra['paired']
            label=f'{game.seats}人・{game.stack}bb・'+('1/1/1' if game.ante else '0.5/1')
            result['label']=label+('・レーキなし' if not game.rake else '')+('・高密度の継続先' if tag=='dense' else '')
            if code=='A2':
                result['label']+='・新しい学習'
            studies.append(result)
            print(code,tag,result['fail'])
    if not studies:
        raise ValueError('no complete results')
    return studies


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>補正込みの同時間比較</title><style>
body{font:15px/1.6 system-ui;max-width:1080px;margin:auto;padding:16px;color:#213949}a{color:#1561a0}h1{font-size:1.45rem}h2{font-size:1.15rem}p{margin:.6em 0}label{display:inline-block;margin:4px 18px 4px 0}select{font:inherit;padding:3px}summary{cursor:pointer}section{border-top:1px solid #acbdc4;margin-top:20px;padding-top:3px}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}th,td{padding:6px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}div{overflow:auto}.up{color:#a13320}.down{color:#086955}small{color:#516474}
</style><a href="./">進捗とLarge</a>　<a href="study81.html#centered">補正の切り分け</a>
<h1>補正時間を含めて、どの手番で更新則を変えるか</h1>
<p>「全手番」は2種類の仮戦略の平均を次の戦略に使います。「再行動」はその席がすでに一度行動した後だけ同じ更新を適用。両案で各席の最初の判断は補正せず、それ以降だけ初回の一様戦略を第一passの応答に置換。通常は更新も補正もなしです。</p>
<p>第二passの時間枠に補正を加算。共通の第一pass・出力・評価は別枠。上限を超えた結果は優位と判定しません。8人の本番解ではありません。</p>
<label>学習 <select id="learner"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>評価ボード <select id="draw"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定する手 <select id="fixed"><option value="same">同じ学習の通常版</option><option value="other">別学習の通常版</option></select></label>
<p>bb単位。逸脱とHeldは1人あたり。Heldは標本を分けた推定で負にもなります。通常版の規定回数の終点で10〜90%混合したRFIに固定したOpen−Foldの絶対差、符号平均、席別の符号平均の絶対値を示します。採点値は学習にも補正にも使いません。</p>
<main></main><script>
const studies=DATA,labels={all:'通常',centered:'全手番',later:'再行動'},get=id=>document.getElementById(id).value,avg=a=>a.reduce((x,y)=>x+y,0)/a.length;
function render(){const g=+get('learner'),draw=+get('draw'),other=get('fixed')==='other';let h='';
for(const t of studies){const train=t.training.filter((r,i)=>g<0||i===g),seeds=train.map(x=>x.seed).join(' / ');let ref;
h+=`<section><h2>${t.label} ｜ ${train[0].budget}秒</h2><p><a href="sequence-${t.code}.html" target="_blank" rel="noopener">レンジと差分</a>　学習 ${seeds}　固定 ${train[0].steps}回　継続先 ${t.bank.seed}　評価 ${t.bank.eval_boards}ボードずつ</p>`;
h+='<div><table><tr><th>更新</th><th>反復</th><th>補正込み秒</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>';
const metrics=rows=>{const p=rows.filter(r=>(g<0||r.learner===g)&&(draw<0||r.draw===draw+t.bank.eval_seed));return ['conv','held','absolute','signed','bias'].map((k,i)=>avg(p.map(x=>(i>=2&&other?x.other:x)[k])))};
for(const m of Object.keys(t.paired)){const label=labels[m],a=metrics(t.paired[m]);if(m==='all')ref=a;
h+=`<tr><td>${label}</td><td>${train.map(r=>r.runs[m].step).join(' / ')}</td><td>${train.map(r=>r.runs[m].used.toFixed(4)).join(' / ')}</td>`+a.map((x,i)=>{const d=i===3?Math.abs(x)-Math.abs(ref[i]):x-ref[i];return `<td class="${d<0?'down':d>0?'up':''}">${x.toFixed(5)}</td>`}).join('')+'</tr>'}
h+='</table></div><p>判定（全標本の平均と学習ごとの逸脱）：'+Object.entries(t.fail).map(([k,v])=>labels[k]+(v.length?' 未達（'+v.join('・')+'）':' 基準を満たす')).join(' ／ ')+'</p>';
if(t.code.startsWith('A')){h+='<details><summary>席別の逸脱とOpenの価格</summary><p>逸脱は席ごとの最適応答利得（人数で割る前）。Openは先に全員がFoldし、RaiseかFoldを選ぶ席だけです。分母は各席の固定混合集合で、BB・SBの自由なCheckは含めません。</p><div><table><tr><th>席</th><th>更新</th><th>逸脱</th><th>固定絶対差</th><th>符号</th></tr>';
for(const [s,name] of [['3','CO'],['0','BTN'],['1','SB'],['2','BB']])for(const [m,rows] of Object.entries(t.paired)){const a=rows.filter(r=>(g<0||r.learner===g)&&(draw<0||r.draw===draw+t.bank.eval_seed)),prices=a.map(r=>(other?r.other:r).seat[s]).filter(Boolean);h+=`<tr><td>${name}</td><td>${labels[m]}</td><td>${avg(a.map(r=>r.gains[s])).toFixed(5)}</td>`+['absolute','signed'].map(k=>`<td>${prices.length?avg(prices.map(r=>r[k])).toFixed(5):'対象外'}</td>`).join('')+'</tr>'}
h+='</table></div></details>'}
if(t.blind){const rows=t.blind.effects.filter(r=>(g<0||r.learner===g)&&(draw<0||r.draw===draw+t.bank.eval_seed));h+=`<details><summary>BB自身の戦略が改善したか</summary><p>BBの全${t.blind.nodes}判断を比較。左2列は相手3席とPostflopの分類・価格をそれぞれ固定し、BBだけを通常から全手番へ替えたEV変化（正なら得）。混合に限らず全ハンドが対象です。</p><p>右3列はBBの逸脱への寄与（負なら改善）。本人は左2列の平均の符号を反転。BBだけを替えて全体を再採点した差から本人分を引いた残りが「再採点」。相手3席の変更分を加えると逸脱の変化になります。通常→全手番の交換順2通りで平均しています。</p><div><table><tr><th>学習</th><th>通常の価格でのEV差</th><th>全手番の価格でのEV差</th><th>本人</th><th>再採点</th><th>相手側</th></tr>`;
for(const r of train){const sample=rows.filter(x=>t.training[x.learner].seed===r.seed);h+=`<tr><td>${r.seed}</td>`+[0,1,'own','repricing','opponents'].map(k=>`<td>${avg(sample.map(x=>typeof k==='number'?x.fixed['2'][k]:x[k])).toFixed(5)}</td>`).join('')+'</tr>'}
h+='</table></div></details>'}
if(t.steps){h+='<details><summary>追加の1回、更新則、補正を分ける</summary><p>通常の時間枠と同じ反復で一度止め、さらに80反復の終点でも比較。採点先・混合集合は同じ。表内の「＋1回」のみ1回余分に進んだ実測の戦略です。これは原因を調べるための比較で時間枠での合否には使いません。</p><div><table><tr><th>更新</th><th>補正</th><th>反復</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>';
for(const [m,rows] of Object.entries({...t.steps,extra:t.paired.later})){const reps=train.map(r=>m.startsWith('full')?r.steps:r.runs[m==='extra'?'later':'all'].step);h+=`<tr><td>${/later|both|extra/.test(m)?'再行動':'通常'}${m==='extra'?'＋1回':''}</td><td>${/correct|both|extra/.test(m)?'あり':'なし'}</td><td>${reps.join(' / ')}</td>`+metrics(rows).map(v=>`<td>${v.toFixed(5)}</td>`).join('')+'</tr>'}
h+='</table></div></details>'}
h+='<details><summary>補正の時間と一致、時間枠の境界</summary><p>学習中の累積値は変えず、保存時の複製だけを補正。通常でも照合用に補正を別途計算しますが、採点には無補正の戦略を使います。Python版はファイルの読み書き込み、組み込み版はメモリ中の加減算。実行形態が異なります。</p><div><table><tr><th>学習・更新</th><th>学習秒</th><th>次の完了秒</th><th>組み込みms</th><th>Python版ms</th><th>最大確率差</th><th>再行動地点</th></tr>';
for(const r of train)for(const [m,u] of Object.entries(r.runs)){const c=u.correction;h+=`<tr><td>${r.seed}・${labels[m]}</td><td>${u.seconds.toFixed(4)}</td><td>${u.next_seconds.toFixed(4)}</td><td>${(1000*c.seconds).toFixed(3)}</td><td>${(1000*c.python).toFixed(2)}</td><td>${c.max_error.toExponential(2)}</td><td>${c.returns}</td></tr>`}
h+='</table></div></details></section>'}
document.querySelector('main').innerHTML=h}
document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    data=json.dumps(collect(a.root),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    a.output.write_text(HTML.replace('DATA',data),encoding='utf-8')
