"""Compare held-out pooling scopes and trace complete seat policies in both price environments."""
from argparse import ArgumentParser
import json
from pathlib import Path
from math import isclose

from ordered_report import validate
from pool_train import BUDGET,FRESH,SCOPES,SEEDS,load
from screen import checksum
from transfer_report import check


def verified(root,code,study):
    path=root/f'{study}-{code}.json'
    extra=load(root/f'{study}-trace.json')[code]
    r=load(path)
    if extra['source']!=checksum(path) or r['code']!=code:
        raise ValueError('wrong trace source')
    for key in ('clock','end'):
        validate(r[key],r['bank']['eval_seed'])
    counts=set()
    for x in extra['rows']:
        i=x['learner']*2+x['draw']-r['bank']['eval_seed']
        a,b=(r['end']['paired'][m][i]['gains'][str(x['actor'])] for m in ('all',x['mode']))
        if (max(abs(x['base']-a),abs(x['after']-b),x['error'])>1e-6 or
                not isclose(x['own'],(x['fixed_old']+x['fixed_new'])/2,abs_tol=1e-12) or
                not isclose(x['own']+x['environment'],x['after']-x['base'],abs_tol=1e-12)):
            raise ValueError('gain attribution mismatch')
        counts.add((x['mode'],x['actor'],i))
    if counts!={(m,p,i) for m in r['end']['paired'] if m!='all' for p in range(3) for i in range(4)} or len(counts)!=len(extra['rows']):
        raise ValueError('missing attribution')
    return r,extra


def collect(root):
    out=[]
    for code,seeds in FRESH.items():
        a,x=verified(root,code,'pool-train')
        b,y=verified(root,code,'blind-train')
        if (tuple(t['seed'] for t in b['training'])!=seeds or b['bank']['eval_seed']!=SEEDS[code]+100
                or len({t['seed'] for r in (a,b) for t in r['training']}|{b['bank']['seed']})!=5
                or any(a['bank'][k]!=b['bank'][k] for k in ('seed','sha256','threads','eval_boards'))
                or x['replay']!=y['replay'] or b['bank']['binary']!=y['replay']):
            raise ValueError('different holdout')
        profiles=[]
        for t in b['training']:
            if t['budget']!=BUDGET[code] or t['steps']!=80 or t['binary']!=b['training'][0]['binary']:
                raise ValueError('unexpected training settings')
            for mode in SCOPES:
                value=t['runs'][mode]
                if not 0<value['step']<t['steps'] or not value['seconds']<=t['budget']<value['next_seconds']<=value['final']:
                    raise ValueError('not bracketed')
                profiles.extend([value['strategy'],value['endpoint']])
        if profiles!=b['bank']['profiles'] or len(set(profiles))!=len(profiles):
            raise ValueError('wrong price order')
        for key in ('clock','end'):
            panel=b[key]
            if panel['fail']!={m:check(panel,m) for m in SCOPES[1:]}:
                raise ValueError('wrong verdict')
            for x1,x2 in zip(panel['paired']['all'],b['end']['paired']['all'],strict=True):
                for f,g in ((x1,x2),(x1['other'],x2['other'])):
                    if any((s['classes'],s['weight'])!=(g['seat'][k]['classes'],g['seat'][k]['weight']) for k,s in f['seat'].items()):
                        raise ValueError('cohort changed during training comparison')
        b['trace']=[x['rows'],y['rows']]
        b['reopen']=y['reopen']
        for entry in b['reopen']:
            for k,metric in [('before',entry['metrics']),('cross',entry['metrics']['cross'])]:
                for key,fn in [('absolute',abs),('signed',float)]:
                    value=sum(h['weight']*sum(map(fn,h[k]))/2 for h in entry['hands'])
                    if not isclose(value,metric[key],abs_tol=1e-10):
                        raise ValueError('hand weights or draw assignment changed')
        out.append(b)
    return out


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>傾きを共有する席の比較</title>
<style>body{max-width:1080px;margin:auto;padding:16px;font:15px/1.55 system-ui;color:#203a4d}a{color:#125d92}h1{font-size:1.45rem}h2{font-size:1.23rem;margin-bottom:4px}h3{font-size:1.08rem}summary{cursor:pointer}section{padding-top:4px;border-top:1px solid #cad5dc;margin-top:16px}p{margin:9px 0}div{overflow:auto}label{margin:3px 10px 3px 0;display:inline-block}select{padding:4px;font:inherit}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{border-bottom:1px solid #d8e0e5;text-align:right;padding:5px 7px}th{background:#eaf3f5}td:first-child,th:first-child{text-align:left}.bad{color:#9f4014}.good{color:#126a53}</style>
<a href="./">進捗とLarge</a>　<a href="study100.html">前の学習と初手の損失</a>
<h1>ブラインドの逸脱が下がったのは、本人の改善か</h1>
<p>新しい学習で、HUの推定をそのままにする通常、全席で傾きを共有、SB・BBだけで共有を比較。共有は同じ地点・同じ席の手の間だけで、他席の値は混ぜません。新しい採点ボードを使い、採点式は同じです。</p>
<label>比較 <select id="stage"><option value="clock">学習時間を固定</option><option value="end">80反復</option></select></label>
<label>学習 <select id="group"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="draw"><option value="-1">両組</option><option value="0">1組目</option><option value="1">2組目</option></select></label>
<label>混合手 <select id="who"><option value="same">自分の通常版</option><option value="other">別学習の通常版</option></select></label>
<p>第2passのみの時間枠。各自の通常版80反復でOpenが10〜90%の手と重みを固定。単位bb。NashConvとHeldは1人あたり。絶対差はOpenとFoldのEV差の絶対値、偏りは席別に符号付きで平均してから絶対値を取ったものです。</p><main></main>
<h2>80反復で本人のPFだけを入れ替える</h2>
<p>各席の逸脱の変化。マイナスが改善。「本人」は本人の戦略を全手番で入れ替えた影響。相手・HU分類・推定価格を通常側で止めた場合と共有側で止めた場合の平均です。「残り」には相手側の変化と再推定が含まれます。「別組の応答」は他方のボード組で決めた応答を使ったときの逸脱の変化。上の学習番号・採点組の選択に連動します。</p><article></article>
<h2>BTNのOpen後の応答で、初手の値はどれだけ変わるか</h2>
<p>新しい80反復の通常版で固定した混合手。各組で、本人がOpen後に再行動するときだけ、もう一方の組で最適化したPF応答を使います。相手とPostflopは同じで、学習結果は変えません。手ごとの平均EV差はOpen−Fold。上の学習番号と採点組に連動。</p><aside></aside>
<script>
const data=DATA,get=k=>document.getElementById(k).value,avg=a=>a.reduce((x,y)=>x+y)/a.length,caption={B:'3人100bb・通常ブラインド',D:'3人40bb・1/1/1'},labels={all:'通常',pool:'全席',blinds:'SB・BB'},td=(v,r=0)=>`<td class="${v<r?'good':v>r?'bad':''}">${v.toFixed(6)}</td>`;
function update(){let main='',lower='';const stage=get('stage'),g=+get('group'),d=+get('draw'),time=stage==='clock',other=get('who')==='other';for(const c of data){const key=c.code,training=c.training.filter((_,i)=>g<0||i===g),pair=f=>training.map(f).join(' / '),chosen=x=>(g<0||x.learner===g)&&(d<0||x.draw===d+c.bank.eval_seed),panel=c[stage];
main+=`<section><h2>${caption[key]} ｜ ${time?training[0].budget+'秒':'80反復'}　<a href="blind-${key}-${stage}.html" target="_blank" rel="noopener">実レンジ・差分</a></h2><p>学習 ${pair(t=>t.seed)}　継続先 ${c.bank.seed}　${c.bank.eval_boards}ボードずつ</p><div><table><tr><th>共有する席</th><th>反復</th><th>秒</th><th>NashConv</th><th>Held</th><th>絶対差</th><th>符号</th><th>偏り</th></tr>`;
let ref;for(const [m,label] of Object.entries(labels)){const rows=panel.paired[m].filter(chosen),values=['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(r=>(other&&i>=2?r.other:r)[k])));if(!ref)ref=values;main+=`<tr><td>${label}</td><td>${pair(t=>time?t.runs[m].step:t.steps)}</td><td>${pair(t=>t.runs[m][time?'seconds':'final'].toFixed(4))}</td>`+values.map((v,j)=>td(v,j===3?v:ref[j])).join('')+'</tr>'}
main+='</table></div><p>全標本で未達の指標：'+Object.entries(panel.fail).map(([k,a])=>labels[k]+'＝'+(a.join('・')||'なし')).join(' ／ ')+'</p></section>';
lower+=`<section><h3>${caption[key]}</h3><div><table><tr><th>学習・共有対象</th><th>席</th><th>逸脱の差</th><th>本人</th><th>残り</th><th>別組の応答</th></tr>`;
for(const [i,mode] of [[0,'pool'],[1,'pool'],[1,'blinds']])for(const actor of [0,1,2]){const xs=c.trace[i].filter(x=>x.actor===actor&&x.mode===mode&&chosen({...x,draw:x.draw+(i?0:100)}));lower+=`<tr><td>${i?'新':'前'}・${labels[mode]}</td><td>${['BTN','SB','BB'][actor]}</td>`+['delta','own','environment','cross'].map(k=>td(avg(xs.map(x=>x[k])))).join('')+'</tr>'}lower+='</table></div></section>'}
let hands='';for(const c of data){const value=(h,k)=>d<0?avg(h[k]):h[k][d];hands+='<section><h3>'+caption[c.code]+'</h3>';
for(const row of c.reopen){if(g>=0&&row.learner!==g)continue;
const val=(k,fn)=>row.hands.reduce((s,h)=>s+h.weight*(d<0?avg(h[k].map(fn)):fn(h[k][d])),0).toFixed(5),cells=h=>`<tr><td>${h.hand}</td><td>${(100*h.open).toFixed(5)}%</td><td>${(100*h.weight).toFixed(2)}%</td><td>${value(h,'before').toFixed(5)}</td><td>${value(h,'cross').toFixed(5)}</td></tr>`;
hands+=`<details><summary>学習${row.learner+1}・${labels[row.mode]}　符号 ${val('before',Number)} → ${val('cross',Number)}　絶対差 ${val('before',Math.abs)} → ${val('cross',Math.abs)}</summary><div><table><tr><th>手</th><th>Open</th><th>固定重み</th><th>元の応答</th><th>別組の応答</th></tr>${row.hands.map(cells).join('')}</table></div></details>`}hands+='</section>'}
document.querySelector('aside').innerHTML=hands;document.querySelector('main').innerHTML=main;document.querySelector('article').innerHTML=lower}document.addEventListener('change',update);update();</script></html>'''


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('records',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    packed=json.dumps(collect(args.records),allow_nan=False,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    args.output.write_text(PAGE.replace('DATA',packed),encoding='utf-8')
