"""Cross-check timed PFs against the independently scored baseline and the paired historical controls."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_report import validate
from ordered_train import BUDGET,load
from screen import checksum
from train_leverage import MODES,SEEDS
from transfer_report import check


def collect(root,cases):
    data={}
    for c in cases:
        r=load(root/f'train-leverage-{c}.json')
        control=load(root/f'centered-{c}-base.json')
        bank=r['bank']
        if (c!=r['case'] or bank['eval_seed']!=SEEDS[c] or len({bank['seed'],*(u['seed'] for u in r['training'])})!=3 or
                len({u['binary'] for u in r['training']})!=1):
            raise ValueError('wrong plan')
        if c!='A' and any(bank[k]!=control['bank'][k] for k in ('sha256','binary','seed','eval_boards','threads')):
            raise ValueError('different continuation')
        files=[]
        for t,ref in zip(r['training'],control['training'],strict=True):
            if (t['seed']!=ref['seed'] or t['steps']!=ref['steps'] or t['runs']['all']['endpoint']!=ref['runs']['all']['sha256']):
                raise ValueError('unmatched baseline')
            for mode in MODES:
                z=t['runs'][mode]
                if not (0<z['step']<t['steps'] and z['seconds']<=t['budget']==BUDGET[c]<z['next_seconds']<=z['final']):
                    raise ValueError('missed budget')
                files.extend((z['strategy'],z['endpoint']['pf-all.json']))
        if files!=bank['profiles']:
            raise ValueError('incorrect PF order')
        for stage in ('clock','end'):
            panel=r[stage]
            validate(panel,bank['eval_seed'])
            for m in MODES:
                for p,q in zip(panel['paired'][m],r['end']['paired']['all'],strict=True):
                    for a,b in ((p,q),(p['other'],q['other'])):
                        if a['seat'].keys()!=b['seat'].keys() or any(a['seat'][s][key]!=v[key] for s,v in b['seat'].items() for key in ('classes','weight')):
                            raise ValueError('changing fixed hands')
            panel['fail']=check(panel,'leverage')
            print(c,stage,panel['fail'])
        hands=load(root/f'leverage-open-{c}.json')
        if hands['source']!=checksum(root/f'train-leverage-{c}.json'):
            raise ValueError('different paired hand scores')
        for stage in ('clock','end'):
            if [t['seed'] for t in hands[stage]]!=[t['seed'] for t in r['training']]:
                raise ValueError('different learners')
            r[stage]['hands']=hands[stage]
        data[c]=r
    return data


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>学習側の外挿抑制</title>
<style>body{font:15px/1.6 system-ui;color:#213949;max-width:1080px;margin:auto;padding:16px}a{color:#1561a0}h1{font-size:1.5rem}h2{font-size:1.25rem}p{margin:.65em 0}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}section{border-top:1px solid #acbdc4;margin-top:15px}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}summary{cursor:pointer}details{margin:.6em 0 1em}.bad{color:#ae401e}.good{color:#086955}</style>
<a href="./">進捗とLarge</a>　<a href="study100.html">手の間で傾きを共有した比較</a>
<h1>学習中に過去の範囲を外れた回帰の影響を抑える</h1>
<p>HUの価値をPFへ戻す際、過去のチェックダウン平均から現在の既知の平均が離れるほど、その手の補正を弱めます。今のボードは今の係数には使いません。採点式・PFの木・平均の取り方は変更なし。</p>
<p>第2passの時間枠内で最後に完了したPFと、同じ反復数まで進めたPFを区別。学習ごとに実行順を反転。通常の最終反復で10〜90%混合した手と重みを両時点で固定し、独立の継続先で採点しました。</p>
<label>比較 <select id="stage"><option value="clock">時間枠内</option><option value="end">同反復</option></select></label><label>学習 <select id="group"><option value="-1">平均</option><option value="0">1</option><option value="1">2</option></select></label><label>ボード <select id="draw"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label><label>固定手 <select id="hands"><option value="same">同じ学習</option><option value="other">別の学習</option></select></label>
<p>単位bb。逸脱とHeldは1人あたり。固定絶対差はOpen−Foldの絶対値、偏りは席ごとの符号平均の絶対値を加重平均。Heldは別組で選択した応答で負にもなります。低下は緑、上昇は赤（符号を除く）。</p><main></main>
<script>const panels=DATA,get=id=>document.getElementById(id).value,avg=a=>a.reduce((s,x)=>s+x,0)/a.length,title={B:'3人100bb・通常ブラインド',D:'3人40bb・1/1/1',A:'4人150bb・1/1/1'};
function render(){const g=+get('group'),d=+get('draw'),stage=get('stage'),clock=stage==='clock',other=get('hands')==='other';let h='';for(const [c,r] of Object.entries(panels)){const selected=r.training.filter((x,i)=>g<0||i===g),pair=f=>selected.map(f).join(' / '),panel=r[stage];let ref;
h+=`<section><h2>${title[c]} ｜ ${clock?r.training[0].budget+'秒':r.training[0].steps+'反復'}　<a target="_blank" rel="noopener" href="leverage-${c}-${stage}.html">実レンジ・差分</a></h2><p>学習 ${pair(t=>t.seed)}　継続先 ${r.bank.seed}　採点 ${r.bank.eval_seed}／${r.bank.eval_seed+1}、各${r.bank.eval_boards}ボード</p><div><table><tr><th>方式</th><th>反復</th><th>秒</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>`;
for(const mode of ['all','leverage']){const rows=panel.paired[mode].filter(x=>(g<0||x.learner===g)&&(d<0||x.draw===d+r.bank.eval_seed));const v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(x=>(i>=2&&other?x.other:x)[k])));if(!ref)ref=v;
h+=`<tr><td>${mode==='all'?'通常':'抑制'}</td><td>${pair(t=>clock?t.runs[mode].step:t.steps)}</td><td>${pair(t=>t.runs[mode][clock?'seconds':'final'].toFixed(4))}</td>`+v.map((x,j)=>`<td class="${j===3?'':x>ref[j]?'bad':x<ref[j]?'good':''}">${x.toFixed(6)}</td>`).join('')+'</tr>'}
h+='</table></div>';if(clock)h+=`<p>次の反復の完了時刻：通常 ${pair(t=>t.runs.all.next_seconds.toFixed(4))}秒、抑制 ${pair(t=>t.runs.leverage.next_seconds.toFixed(4))}秒。</p>`;
h+=`<details><summary>全反復での抑制の大きさ</summary><p>対象の回帰計算 ${pair(t=>t.runs.leverage.fits)} 回、係数が半分以下になる計算 ${pair(t=>t.runs.leverage.halved)} 回。追加分散÷元の分散の最大値 ${pair(t=>t.runs.leverage.max_ratio.toPrecision(4))}。</p></details>`;
h+='<details><summary>初手を両方式で公平に比べる（2組とも使用）</summary><p>各方式の最終反復で混合する手を使い、両方なら小さい重み、いずれかなら大きい重みで固定。全手は実コンボ比。「積」は2組のOpen−Foldの積の平均（bb²）。「初手Held」は一方でOpenかFoldを選び、逆の組で測った利得です。各席までの到達を含みません。数値は通常 → 抑制。</p><div><table><tr><th>席</th><th>固定手</th><th>手数</th><th>絶対差</th><th>符号</th><th>積</th><th>初手Held</th></tr>';
const sets=panel.hands.filter((t,i)=>g<0||i===g);for(const s of Object.keys(sets[0].seats))for(const [k,name] of Object.entries({base:'通常',candidate:'抑制',both:'両方',either:'いずれか',full:'全手'})){const a=sets.map(t=>t.seats[s][k]);h+=`<tr><td>${['BTN','SB','BB','CO'][s]}</td><td>${name}</td><td>${a.map(t=>t.count).join(' / ')}</td>`+(a.some(t=>!t.count)?'<td colspan="4">共通手なし</td>':['absolute','signed','cross','held'].map(f=>'<td>'+[0,1].map(i=>avg(a.map(t=>t.estimates[i][f])).toFixed(5)).join(' → ')+'</td>').join(''))+'</tr>'}
h+='</table></div></details></section>'}document.querySelector('main').innerHTML=h}document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    args=p.parse_args()
    args.out.write_text(PAGE.replace('DATA',json.dumps(collect(args.root,args.cases),allow_nan=False,separators=(',',':'))),encoding='utf-8')
