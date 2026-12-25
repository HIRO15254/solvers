"""Render current matched cash transfer outcomes without dropping failed cases."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from statistics import mean

from panel_check import check as check_panel
from screen import checksum
from transfer_game import GAMES,MODES,OPEN_PAIRS


LABELS={'B':'通常のブラインド','C':'レーキなし','D':'40bb・BB Ante','E':'200bb・深いスタック',
        'F':'2.5bb Open・75% bet','G':'6人・BB Ante',
        'H':'応答量維持の追試：140bb・66% bet','I':'応答量維持の追試：80bb・33% bet',
        **{code:f'{other}のOpenサイズだけ変更' for code,other in OPEN_PAIRS.items()}}
LIMITS={'conv':'逸脱','held':'Held','absolute':'固定絶対差','bias':'席別偏り','other_abs':'別学習の絶対差','other_bias':'別学習の偏り'}


def check(data,name):
    ref=data['summary']['all']
    test=data['summary'][name]
    rows=data['paired']
    reasons=[label for k,label in LIMITS.items() if test[k]>ref[k]]
    for g in (0,1):
        d=mean(x['conv']-y['conv'] for x,y in zip(rows[name],rows['all'],strict=True) if x['learner']==g)
        if d>=0:
            reasons.append(f'学習{g+1}の逸脱')
    return reasons


def collect(root):
    panels={}
    for code,g in GAMES.items():
        path=root/f'transfer-{code}.json'
        r=dict(label=LABELS[code],game=asdict(g))
        panels[code]=r
        if not path.exists():
            continue
        d=json.loads(path.read_bytes())
        if d['code']!=code or d['game']!=asdict(g):
            raise ValueError('wrong game')
        seeds=[x['training']['seed'] for x in d['training']]+[d['bank']['seed']]
        if len(set(seeds))!=3:
            raise ValueError('training seed reused')
        for mode in MODES:
            rows=d['paired'][mode]
            if [(x['learner'],x['draw']) for x in rows]!=[(i,d['bank']['eval_seed']+j) for i in (0,1)for j in (0,1)]:
                raise ValueError('unpaired data')
            for x,y in zip(rows,d['paired']['all'],strict=True):
                for p,q in ((x,y),(x['other'],y['other'])):
                    if {k:s['classes'] for k,s in p['seat'].items()}!={k:s['classes'] for k,s in q['seat'].items()}:
                        raise ValueError('cohort changed')
        reply=root/f'transfer-reply-{code}.json'
        if reply.exists():
            extra=json.loads(reply.read_bytes())
            if d['paired']['all']!=extra['paired']['all']:
                raise ValueError('different controls for response constraints')
            for mode in ('continue','reply'):
                d['paired'][mode]=extra['paired'][mode]
                d['summary'][mode]=extra['summary'][mode]
        r['rows']=d['paired']
        r['seconds']=[p['training']['time']['seconds'] for p in d['training']]
        r['ms']={mode:[p[mode]['seconds']*1000 for p in d['training']] for mode in MODES[1:]}
        if reply.exists():
            for mode in ('continue','reply'):
                r['ms'][mode]=[1000*extra['training'][g+'-'+mode]['seconds'] for g in 'ab']
        r['fail']={mode:check(d,mode) for mode in r['ms']}
        r['steps']=d['bank']['steps']
        r['boards']=d['bank']['eval_boards']
        r['seeds']=seeds
        print(code,r['fail'])
    return panels


def opening_pairs(panels):
    rows=[]
    for code,other in OPEN_PAIRS.items():
        pair=[panels[other],panels[code]]
        if not all('rows' in p for p in pair):
            continue
        a,b=pair
        if any(a[k]!=b[k] for k in ('seeds','boards','steps')) or (
                [x['draw'] for x in a['rows']['all']]!=[x['draw'] for x in b['rows']['all']]):
            raise ValueError('opening pair is not matched')
        for k in sorted((code,other),key=lambda k:GAMES[k].opening):
            p=panels[k]
            changes=[]
            for key in ('conv','held','absolute','bias'):
                delta=mean(x[key]-y[key] for x,y in zip(p['rows']['joint'],p['rows']['all'],strict=True))
                changes.append(f'<td>{delta:+.5f}</td>')
            passed='未達' if p['fail']['joint'] else '合格'
            rows.append(f'<tr><td>{other}/{code}</td><td>{k}・{GAMES[k].opening/GAMES[k].bb:g}bb</td>'+
                        ''.join(changes)+f'<td>{passed}</td></tr>')
    if not rows:
        return ''
    return '''<section><h2>Openサイズだけを変更したらどうなるか</h2>
<p>各行はその木の対照に対する併用の差。負が改善。組ごとに学習・評価seedを統一。混合する手は各対照で固定しました。ポット額や合法なリレイズは変化し得ます。Largeのサイズ比較ではありません。</p>
<div><table><tr><th>組</th><th>条件・Open</th><th>逸脱/人</th><th>Held/人</th><th>絶対差</th><th>席別偏り</th><th>判定</th></tr>'''+''.join(rows)+'</table></div></section>'


def decision_loss(root):
    path=root/'transfer-loss.json'
    if not path.exists():
        return ''
    data=json.loads(path.read_bytes())
    block=''
    for group,title in [('same','元の対照で固定'),('other','別学習の対照で固定')]:
        lines=[]
        for code,r in data.items():
            if r['source']!=checksum(root/f'transfer-{code}.json'):
                raise ValueError('mismatched decision loss')
            values=r['summary'][group]
            cells=''.join(f'<td>{values[k]:.5f}</td>' for k in ('old','direct','open_price','response_price','joint'))
            lines.append(f'<tr><td>{code}</td>{cells}</tr>')
        block+=f'<h3>{title}</h3><div><table><tr><th>条件</th><th>元の損失</th><th>＋配分変更</th><th>＋Openの価格変化</th><th>＋応答の価格変化</th><th>併用後の損失</th></tr>'+''.join(lines)+'</table></div>'
    return '''<section><h2>最初の選択だけを見ると、何が改善したか</h2>
<p>固定混合で、より高いEVの行動を必ず選ぶ場合との差（bb）。各行の中央3列は変化分で負が改善です。元の行動EVを固定してOpenの配分を変更し、次にOpen変更後、最後に応答変更後のEVで差を測ります。両学習の平均を表示。後の手番まで最適に打ち直すNashConvや、行動EV同士の差とは異なります。</p>'''+block+'</section>'


def storage_cost(root):
    parts=[]
    for prefix,label in [('storage','精算係数の保存形式'),('combined','AVX2と保存形式の組合せ')]:
        rows=[]
        for key,trial in [('3','3人・全手'),('4','4人・全手'),('8','8人・差額版5手'),('std','8人・標準版9手')]:
            for order in ('ABCD','DCBA'):
                path=root/f'{prefix}-{order}-{key}.json'
                if not path.exists():
                    continue
                record=json.loads(path.read_bytes())
                if record['layouts']!=order:
                    raise ValueError('wrong storage order')
                ref=root/('panel-std.json' if key=='std' else f'plane-replay-{key}.json')
                checks=check_panel(path,ref)
                seconds=sum(t for r in record['rows'] for k,t in zip(r['order'],r['seconds'],strict=True) if k=='A')
                cells=''.join(f'<td>{(checks[k][0]-1)*100:+.1f}%</td>' for k in 'BCD')
                rows.append(f'<tr><td>{trial}</td><td>{order}</td><td>{seconds:.3f}</td>{cells}</tr>')
        if rows:
            names=('圧縮直読','倍精度','1回展開') if prefix=='storage' else ('AVX2のみ','＋倍精度','＋1回展開')
            parts.append(f'<section><h2>{label}</h2><p>3人精算だけの時間。全列が同じ表の通常版に対する変化率。負が短縮。席ごとに順序をずらして往復。8人は保存解の自分の手のみを抽出し、相手の全クラス、全席を使用。精算値がビット一致した測定で、求解全体の速度ではありません。</p><div><table><tr><th>対象</th><th>初期順</th><th>通常（秒）</th>'+''.join(f'<th>{n}</th>' for n in names)+'</tr>'+''.join(rows)+'</table></div></section>')
    return ''.join(parts)


def experiments(root):
    exact=[]
    cross=[]
    for code in LABELS:
        path=root/f'transfer-exact-{code}.json'
        if path.exists():
            d=json.loads(path.read_bytes())
            if d['code']!=code or [x['order'] for x in d['cases']]!=[['plain','reuse'],['reuse','plain']]:
                raise ValueError('unexpected cache experiment')
            for r in d['cases']:
                if len(r['sha256'])!=8 or len(r['metrics'])!=2:
                    raise ValueError('incomplete exact test')
                exact.append(f"<tr><td>{code}・{r['seed']}</td>"+''.join(
                    f'<td>{r[t][k]:.2f}</td>' for t in ('seconds','wall') for k in ('plain','reuse'))+'</tr>')
    for key in 'BE':
        other='E' if key=='B' else 'B'
        path=root/f'transfer-cross-{other}.json'
        if not path.exists():
            continue
        pair=[json.loads(p.read_bytes()) for p in (root/f'transfer-{key}.json',path)]
        if len({(x['bank']['seed'],x['bank']['eval_seed']) for x in pair})!=1:
            raise ValueError('unpaired evaluator')
        for i in (0,1):
            if len({x['training'][i]['training']['seed'] for x in pair})!=1:
                raise ValueError('unpaired learners')
            for d in sorted(pair,key=lambda d:d['game']['stack']):
                seed=d['training'][i]['training']['seed']
                cells=''
                for mode in ('mass','joint'):
                    for metric in ('conv','absolute','bias'):
                        delta=mean(a[metric]-b[metric] for a,b in zip(d['paired'][mode],d['paired']['all'],strict=True) if a['learner']==i)
                        cells+=f'<td>{delta:+.5f}</td>'
                cross.append(f"<tr><td>{seed}・{d['game']['stack']}bb</td>{cells}</tr>")
    html=''
    if cross:
        html+='''<section><h2>100bbと200bbを同じseedで比べる</h2><p>各行は対照との差、負が改善。各ペアの学習・採点先・ボードのseedは共通。各対照で混合する手を固定しています。上の切替とは独立です。</p><div><table><tr><th>学習・stack</th><th colspan=\"3\">Openのみ</th><th colspan=\"3\">応答も併用</th></tr><tr><th></th><th>逸脱/人</th><th>絶対差</th><th>席別偏り</th><th>逸脱/人</th><th>絶対差</th><th>席別偏り</th></tr>'''+''.join(cross)+'</table></div></section>'
    if exact:
        html+='''<section><h2>計算だけを節約する試験</h2><p>研究版で3人精算の係数を再利用。対照と戦略・行動EVなど8ファイルがバイト一致した結果。24回、単位は秒。製品版との速度比較ではありません。</p><div><table><tr><th>条件・seed</th><th>学習：対照</th><th>再利用</th><th>評価等込み：対照</th><th>再利用</th></tr>'''+''.join(exact)+'</table></div></section>'
    return html


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>別ルールへの転用試験</title><style>body{max-width:1100px;margin:auto;padding:16px;font:15px/1.55 system-ui;color:#1f354a}h1{font-size:1.35rem}h2{font-size:1.1rem}p{margin:.6em 0}label{margin-right:18px;white-space:nowrap}select{padding:4px;font:inherit}section{border-top:1px solid #cbd7e2;margin:16px 0}div{overflow-x:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}td,th{text-align:right;border-bottom:1px solid #dfe7f1;padding:5px 8px}th,td:first-child{background:#f1f6fb}td:first-child,th:first-child{text-align:left}small{color:#486279}a{color:#18569f}summary{cursor:pointer}.up{color:#00714c}.down{color:#b33728}</style>
<h1>別ルールでも、同じ配分の変更が効くか</h1><p>元の8人の木とは別の小規模試験。Openや応答の総コンボ数を保ってハンドを入れ替えます。対照は変更前、Openは初手のみ、併用は最初の応答も変更。レンジは各条件のリンクから比較できます。</p>
<label>学習 <select id="group"><option value="all">両方</option><option value="0">1</option><option value="1">2</option></select></label><label>混合ハンド <select id="cohort"><option value="same">同じ対照で固定</option><option value="other">別の学習で固定</option></select></label><label>比較 <select id="diff"><option value="0">実測値</option><option value="1">対照との差</option></select></label>
<p>単位はbb。緑は改善、赤は悪化。固定符号は平均が0に近いほど良好。席別偏りは各席で符号付き平均を取ってから絶対値にし、席間の相殺を除いた値です。Heldは応答の選択と採点に別標本を使う推定値で、負になることもあります。</p>
<details><summary>判定基準と限界</summary><p>判定は表示設定によらず、学習2件×独立ボード2組で固定。1条件につき別の学習で作ったPostflop継続先を1組だけ使用。NashConv/人とHeld/人、両固定集合でのEV絶対差・席別偏りが平均で悪化せず、両学習のNashConv/人がそれぞれ低下することを要求します。4標本は独立な4学習ではありません。符号付き平均そのものは逆方向の誤差が相殺されるため判定には使いません。合格しても8人への適用を意味しません。</p></details>
<p>追加の検証では、Open後に1人から3betされたときのFold総量を保つ案と、Callや4betを含む各行動の総量を保つ案も比較します。H・Iはこの検証で初めて使うルールです。</p>
<main></main>EXPERIMENTS<script>const panels=DATA,sel=id=>document.getElementById(id).value,avg=a=>a.reduce((x,y)=>x+y,0)/a.length,labels={all:'対照',mass:'Open',joint:'併用',continue:'Fold維持',reply:'全応答量維持'};
function seats(p,all,id,other,diff){
 const order=p.game.seats===6?[3,4,5,0,1,2]:[0,1,2],names=['BTN','SB','BB','UTG','HJ','CO'];
 let s='<details><summary>席ごとの逸脱・混合ハンドの数・EV差</summary><div><table><tr><th>席</th><th>配分</th><th>逸脱</th><th>混合クラス数（学習順）</th><th>絶対差</th><th>符号</th><th>偏り</th></tr>';
 for(const i of order){let base;
 for(const [key,tag]of Object.entries(labels)){
 if(!p.rows[key])continue;
 const r=p.rows[key].filter(x=>all||x.learner===id),v=r.map(x=>(other?x.other:x).seat[i]);
 const vals=[avg(r.map(x=>x.gains[i]))];if(v[0])vals.push(avg(v.map(x=>x.absolute)),avg(v.map(x=>x.signed)),avg(v.map(x=>Math.abs(x.signed))));
 if(key==='all')base=vals;
 const cells=vals.map((x,j)=>`<td>${(diff&&key!=='all'?x-base[j]:x).toFixed(5)}</td>`);
 const n=v[0]?v.filter((_,j)=>j%2===0).map(x=>x.classes.length).join(' / '):'—';
 s+=`<tr><td>${names[i]}</td><td>${tag}</td>${cells[0]}<td>${n}</td>${cells.length>1?cells.slice(1).join(''):'<td colspan="3">RFI対象外</td>'}</tr>`}}
 return s+'</table></div></details>'}
function render(){const all=sel('group')==='all',id=+sel('group'),other=sel('cohort')==='other',diff=+sel('diff'),cost=a=>all?avg(a):a[id];let html='';
for(const [code,p]of Object.entries(panels)){const g=p.game;html+=`<section><h2>${code}　${p.label}</h2><small>${g.seats}人・${g.stack}bb・${1/g.bb}/1・BBA ${g.ante}・${g.rake?'5% 上限4bb 切上げ'+1/g.bb+'bb':'レーキなし'}・Open ${g.opening/g.bb}bb・対BTNのSB/BB 3bet ${g.sb3}/${g.bb3}bb・Postflop ${g.bet}% bet</small>`;
if(!p.rows){html+='<p>未集計</p></section>';continue}
if(g.seats===6)html+='<p><b>短時間の診断専用。</b>学習は2ボード、UTGの固定混合は各学習2クラス。実戦向けの解ではありません。</p>';
html+=`<p><a href="cash-${code}.html" target="_blank" rel="noopener">6戦略のレンジと差分</a>　${p.steps}回、学習${cost(p.seconds).toFixed(2)}秒。seed ${p.seeds.slice(0,2).join('/')}、採点先 ${p.seeds[2]}、各${p.boards}ボード</p><div><table><tr><th>配分</th><th>NashConv/人</th><th>Held/人</th><th>最大席</th><th>EV絶対差</th><th>固定符号</th><th>席別偏り</th><th>変換ms</th></tr>`;let base;
for(const [mode,name]of Object.entries(labels)){if(!p.rows[mode])continue;const rows=p.rows[mode].filter(x=>all||x.learner===id),vals=['conv','held','worst','absolute','signed','bias'].map((k,i)=>avg(rows.map(x=>other&&i>=3?x.other[k]:x[k])));if(mode==='all')base=vals;
html+=`<tr><td>${name}</td>`+vals.map((v,i)=>{const d=(i===4?Math.abs(v)-Math.abs(base[i]):v-base[i]),x=diff&&mode!=='all'?v-base[i]:v;return `<td class="${Math.abs(d)<.000005?'':d<0?'up':'down'}">${x>0&&(i===4||diff&&mode!=='all')?'+':''}${x.toFixed(5)}</td>`}).join('')+`<td>${mode==='all'?'—':cost(p.ms[mode]).toFixed(0)}</td></tr>`}
html+='</table></div>';if(p.rows.reply)html+=`<p><a href="reply-${code}.html" target="_blank" rel="noopener">3betへの応答量を保つ案と対照のレンジ</a></p>`;
html+=seats(p,all,id,other,diff)+'<p>'+Object.entries(p.fail).map(([k,a])=>labels[k]+'：'+(a.length?'未達（'+a.join('・')+'）':'条件内で合格')).join('<br>')+'</p></section>'}
document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('dest',type=Path)
    a=p.parse_args()
    panels=collect(a.root)
    page=HTML.replace('EXPERIMENTS',opening_pairs(panels)+decision_loss(a.root)+experiments(a.root)+storage_cost(a.root))
    a.dest.write_text(page.replace('DATA',json.dumps(panels,allow_nan=False,separators=(',',':'))),encoding='utf-8')
