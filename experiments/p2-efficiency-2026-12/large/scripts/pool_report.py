"""Verify time brackets, independent pricing and complete control hashes before publication."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_report import validate
from screen import checksum
from pool_train import BUDGET,MODES,SEEDS,load
from transfer_report import check


def collect(root):
    panels=[]
    for c in SEEDS:
        path=root/f'pool-train-{c}.json'
        if c=='A' and not path.exists():
            continue
        rec=load(path)
        controls=load(root/f'centered-{c}-base.json')
        bank=rec['bank']
        if (rec['code']!=c or bank['eval_seed']!=SEEDS[c] or len({bank['seed'],*(t['seed'] for t in rec['training'])})!=3
                or any(rec['training'][0]['binary']!=t['binary'] for t in rec['training'])):
            raise ValueError('wrong trial plan')
        if c!='A' and any(controls['bank'][k]!=bank[k] for k in ('sha256','seed','binary','eval_boards','threads')):
            raise ValueError('different independent evaluation')
        hashes=[]
        for r,control in zip(rec['training'],controls['training'],strict=True):
            old=control['runs']['all']['sha256']
            if (r['seed']!=control['seed'] or r['steps']!=control['steps'] or r['config']!=old['input.toml'] or
                    r['prefix']!=next(v for k,v in old.items() if k.startswith('prefix-')) or
                    any(r['runs']['all'][k]!=old[f] for k,f in [('hu','hu-all.bin.zst'),('endpoint','pf-all.json'),
                                                                ('tables','frozen-tables.bin')])):
                raise ValueError('inconsistent reference endpoint')
            for mode in MODES:
                t=r['runs'][mode]
                if not (0<t['step']<r['steps'] and t['seconds']<=r['budget']==BUDGET[c]<t['next_seconds']<=t['final']):
                    raise ValueError('unbracketed clock')
                hashes.extend([t['strategy'],t['endpoint']])
        if hashes!=bank['profiles']:
            raise ValueError('unexpected pricing order')
        for stage in ('clock','end'):
            d=rec[stage]
            validate(d,bank['eval_seed'])
            if d['fail']!=check(d,'pool'):
                raise ValueError('wrong verdict')
            print(c,stage,d['fail'])
        for x,y in zip(rec['end']['paired']['all'],rec['clock']['paired']['all'],strict=True):
            for a,b in ((x,y),(x['other'],y['other'])):
                if [(k,v['classes'],v['weight']) for k,v in a['seat'].items()]!=[(k,v['classes'],v['weight']) for k,v in b['seat'].items()]:
                    raise ValueError('different fixed hands')
        if c in ('B','D'):
            hands=load(root/'pool-hands.json')[c]
            if hands['source']!=checksum(path):
                raise ValueError('stale symmetric cohort panel')
            rec['hands']=hands['paired']
            for x,y,z in zip(rec['hands'],rec['end']['paired']['all'],rec['end']['paired']['pool'],strict=True):
                if (x['learner'],x['draw'],x['fixed']['all']['before'],x['fixed']['all']['after'])!=(
                        y['learner'],y['draw'],y['seat']['0']['absolute'],z['seat']['0']['absolute']):
                    raise ValueError('different prices')
        panels.append(rec)
    return panels


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>学習時の傾き共有</title><style>body{font:15px/1.6 system-ui;color:#213949;max-width:1080px;margin:auto;padding:16px}a{color:#1561a0}h1{font-size:1.5rem}h2{font-size:1.25rem}p{margin:.65em 0}label{display:inline-block;margin:3px 10px 3px 0}select{font:inherit;padding:3px}section{border-top:1px solid #acbdc4;margin-top:15px}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}summary{cursor:pointer}details{margin:.6em 0 1em}.bad{color:#ae401e}.good{color:#086955}</style>
<a href="./">進捗とLarge</a>　<a href="study99.html">採点側だけを変えた比較</a>
<h1>学習中に、手ごとの推定と全体の推定を混ぜる</h1>
<p>HUで実際にプレイする価値とチェックダウンの差を、PFに戻すときの補正を変更。履歴が短いか、既知の平均が過去の標本から離れているときほど、同じ地点・同じ席の他の手も使います。今回のボードは今回の係数に使いません。</p>
<p>時間枠は第2passの学習で、共通の第1pass・評価・保存は別。学習seedごとに実行順を反転。通常の最終反復で10〜90%混合した手と重みを固定し、学習に使わない継続先と2組のボードで同じ採点式を使います。新しい採点式との併用はしていません。</p>
<label>比較 <select id="stage"><option value="clock">時間枠内の最終反復</option><option value="end">同じ反復数</option></select></label>
<label>学習 <select id="group"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード <select id="draw"><option value="-1">両方</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<label>固定手 <select id="hands"><option value="same">同じ学習の通常版</option><option value="other">別学習の通常版</option></select></label>
<p>単位bb。逸脱とHeldは1人あたり。固定絶対差はOpen−Foldの絶対値、偏りは席ごとの符号平均の絶対値を加重平均。Heldは別標本での推定で負にもなります。判定は両学習の逸脱がそれぞれ減少し、平均のHeld、両固定集合の絶対差・偏りが悪化しないこと。</p><main></main>
<script>
const panels=DATA,get=id=>document.getElementById(id).value,avg=a=>a.reduce((s,x)=>s+x,0)/a.length,title={B:'3人100bb・通常ブラインド',D:'3人40bb・1/1/1',A:'4人150bb・1/1/1'};
function render(){const g=+get('group'),d=+get('draw'),stage=get('stage'),clock=stage==='clock',other=get('hands')==='other';let h='';
for(const r of panels){const selected=r.training.filter((x,i)=>g<0||i===g),pair=f=>selected.map(f).join(' / '),panel=r[stage];let ref;
h+=`<section><h2>${title[r.code]} ｜ ${clock?r.training[0].budget+'秒':r.training[0].steps+'反復'}　<a target="_blank" rel="noopener" href="pool-${r.code}-${stage}.html">実レンジ・差分</a></h2><p>学習 ${pair(t=>t.seed)}　継続先 ${r.bank.seed}　${r.bank.eval_boards}ボードずつ</p><div><table><tr><th>方式</th><th>反復</th><th>秒</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>`;
for(const mode of ['all','pool']){const rows=panel.paired[mode].filter(x=>(g<0||x.learner===g)&&(d<0||x.draw===d+r.bank.eval_seed));const v=['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(x=>(i>=2&&other?x.other:x)[k])));if(!ref)ref=v;
h+=`<tr><td>${mode==='all'?'通常':'共有'}</td><td>${pair(t=>clock?t.runs[mode].step:t.steps)}</td><td>${pair(t=>t.runs[mode][clock?'seconds':'final'].toFixed(4))}</td>`+v.map((x,j)=>`<td class="${j===3?'':x>ref[j]?'bad':x<ref[j]?'good':''}">${x.toFixed(6)}</td>`).join('')+'</tr>'}
h+='</table></div><p>全標本での判定：'+(panel.fail.length?'未達（'+panel.fail.join('・')+'）':'通過')+'</p>';
if(clock)h+=`<p>次の反復の完了時刻：通常 ${pair(t=>t.runs.all.next_seconds.toFixed(4))}秒、共有 ${pair(t=>t.runs.pool.next_seconds.toFixed(4))}秒。</p>`;
if(r.hands && !clock){h+='<h3>BTNの初手だけを変えられるときの損失</h3><p>下表は手の選び方を行ごとに固定。学習・ボードは上の選択に連動。両方で混合する手は重みの小さい方、どちらかで混合する手は大きい方。全手は実コンボ数。初手の損失は同じ継続戦略のままOpenかFoldの良い方を選ぶと増えるEV。増減を確率変更と価格変更に分解しています。</p><div><table><tr><th>固定する手</th><th>クラス数</th><th>絶対差 通常</th><th>共有</th><th>初手損失 通常</th><th>共有</th><th>確率分</th><th>価格分</th></tr>';
for (const [key,label] of Object.entries({all:'通常で混合',pool:'共有で混合',both:'両方で混合',any:'どちらかで混合',full:'全手'})){
const xs=r.hands.filter(x=>(g<0||x.learner===g)&&(d<0||x.draw===d+r.bank.eval_seed)).map(x=>x.fixed[key]);
h+=`<tr><td>${label}</td><td>${pair(t=>r.hands[2*r.training.indexOf(t)].fixed[key]?.n??0)}</td>`+(xs.some(x=>!x)?'<td colspan="6">共通手なし</td>':['before','after','old_loss','loss','policy','quote'].map(k=>`<td>${avg(xs.map(x=>x[k])).toFixed(6)}</td>`).join(''))+'</tr>'}h+='</table></div>'}
h+='</section>'}document.querySelector('main').innerHTML=h}document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    packed=json.dumps(collect(args.root),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(PAGE.replace('DATA',packed),encoding='utf-8')
