"""Validate clocked balance panels, including the native one-more-iteration comparison."""
from argparse import ArgumentParser
import json
from pathlib import Path

from balance_clock import CASES
from ordered_report import validate
from ordered_train import load
from screen import checksum
from transfer_report import check


def collect(root):
    panels=[]
    for code in CASES:
        d=load(root/f'balance-clock-{code}.json')
        bank=d['bank']
        records=d['training']
        if d['code']!=code or len(records)!=2 or len({bank['seed'],*(x['seed'] for x in records)})!=3:
            raise ValueError('not a paired independent run')
        validate(d,bank['eval_seed'])
        fail=check(d,'adjusted')
        if any(x['seconds']+x['extra']>x['budget'] for x in records):
            fail.append('時間超過')
        if d['fail']!=fail or any(x['extra']<=0 for x in records):
            raise ValueError('wrong cost or decision')
        if code=='F':
            old=load(root/'curve-balance-F.json')
            if (bank['eval_seed']!=68000 or bank['sha256']!=old['bank']['sha256'] or
                    bank['profiles']!=[x[k] for x in records for k in ('original','adjusted','following')]):
                raise ValueError('changed extra-step environment')
            for a,b in zip(records,old['training'],strict=True):
                if (a['original']!=b['before'] or a['seed']!=b['seed'] or a['steps']!=b['steps'] or
                        a['error']>1e-12 or a['budget']!=a['seconds']+a['next_seconds']):
                    raise ValueError('different native reference')
            comparison={k:{'all':d[k]['following'],'adjusted':d[k]['adjusted']} for k in ('paired','summary')}
            if d['against_next']!=check(comparison,'adjusted'):
                raise ValueError('wrong next-step decision')
        else:
            late=code.endswith('-long')
            if late:
                path=root/f"ordered-late-{code[0]}-{'dense' if code[0]=='A' else 'base'}.json"
            else:
                path=root/('sequence-A-dense.json' if code=='A' else f'centered-{code}-base.json')
            prior=load(path)
            if (d['source']!=checksum(path) or prior['paired']['expand' if late else 'all']!=d['paired']['all']
                    or any(prior['bank'][k]!=bank[k] for k in ('binary','sha256','eval_seed','eval_boards','threads'))
                    or bank['profiles']!=[x['adjusted'] for x in records]):
                raise ValueError('different clock control')
            for x,y in zip(records,prior['training'],strict=True):
                t=y['clock'] if late else y['runs']['all']
                if (x['seed']!=y['seed'] or x['original']!=t['strategy'] or x['steps']!=t['step'] or
                        x['budget']!=y['budget'] or x['seconds']!=t['seconds'] or not t['seconds']<=x['budget']<t['next_seconds']):
                    raise ValueError('unmatched reference clock')
        panels.append(d)
        print(code,fail,d.get('against_next'))
    return panels


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>追加1反復とハンド配分の比較</title><style>
body{font:15px/1.6 system-ui;color:#213949;max-width:1080px;margin:auto;padding:16px}a{color:#1561a0}p{margin:.6em 0}h1{font-size:1.5rem}h2{font-size:1.16rem}select{font:inherit;padding:3px}label{display:inline-block;margin:3px 15px 3px 0}section{border-top:1px solid #acbdc4}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}div{overflow:auto}th,td{padding:5px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th:first-child,td:first-child{text-align:left}th{background:#eef5f7}.win{color:#086955}.loss{color:#a13320}small{color:#516474}
</style><a href="./">進捗とLarge</a>　<a href="study93.html">配分型の定義・他の条件</a>
<h1>次の1反復と、今の戦略の配分を変える場合</h1>
<p>同じ学習の平均戦略を元に、元の手の分布で各行動の総量を保ちながら配分を変えます。最初の比較は80回から同じ学習をもう1回進めた場合。残りは通常版が時間枠内に完了した最後の反復に配分変更の時間も加えた比較です。</p>
<p>第二passと補正にかかる時間。共通の第一pass・出力・採点は別枠。1人あたりのNashConvとHeld、固定した10〜90%混合のOpen−Foldの絶対差・符号平均・席別の偏りをbbで表示。Heldは標本を分けた推定で負にもなります。長い枠と短い枠は同じ種の学習で、独立な標本には数えません。</p>
<p>時間枠の比較では、手を選ぶ基準は通常版の終点（3人100bbは80回、40bbは80回、4人は56回）。枠末の戦略に合わせて選び直しません。長い枠では精算を一括展開した版を両方に使用。判定は両学習の逸脱がそれぞれ下がり、全体のHeldと両方の固定集合での絶対差・席別偏りが平均で悪化しないこと。</p>
<label>学習 <select id="learner"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード組 <select id="draw"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定する手 <select id="fixed"><option value="same">同じ学習の通常版</option><option value="other">別学習の通常版</option></select></label>
<main></main><script>
const panels=DATA,names={F:'3人100bb・2.5bb Open',A:'4人150bb・1/1/1',B:'3人100bb・0.5/1',D:'3人40bb・1/1/1'},labels={all:'通常',adjusted:'配分型',following:'追加1回'},get=id=>document.getElementById(id).value,avg=a=>a.reduce((s,x)=>s+x,0)/a.length;
const decision=a=>a.length?'未達（'+a.join('・')+'）':'基準を満たす';
function render(){const g=+get('learner'),d=+get('draw'),other=get('fixed')==='other';let h='';
for(const r of panels){const train=r.training.filter((x,i)=>g<0||i===g),pair=f=>train.map(f).join(' / '),native=r.code==='F';let ref;
h+=`<section><h2>${names[r.code[0]]}${r.code.endsWith('-long')?'・長い時間枠':''} ｜ ${pair(t=>t.budget.toFixed(3))}秒</h2><p><a href="clock-${r.code}.html" target="_blank" rel="noopener">実レンジと差分</a>　学習 ${pair(t=>t.seed)}　継続先 ${r.bank.seed}　評価 ${r.bank.eval_boards}ボードずつ</p><div><table><tr><th>方式</th><th>反復</th><th>秒</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>`;
for(const m of Object.keys(labels)){if(!(m in r.paired))continue;const rows=r.paired[m].filter(x=>(g<0||g===x.learner)&&(d<0||x.draw===r.bank.eval_seed+d));const a=['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(x=>(i>=2&&other?x.other:x)[k])));if(!ref)ref=a;
h+=`<tr><td>${labels[m]}</td><td>${pair(t=>t.steps+(m==='following'?1:0))}</td><td>${pair(t=>(m==='following'?t.budget:t.seconds+(m==='adjusted'?t.extra:0)).toFixed(5))}</td>`+a.map((x,i)=>{const v=i===3?Math.abs(ref[i])-Math.abs(x):ref[i]-x;return `<td class="${v>0?'win':v<0?'loss':''}">${x.toFixed(6)}</td>`}).join('')+'</tr>'}
h+=`</table></div><p>${native?'メモリ内での補正':'読み込み済みの戦略からの補正'} ${pair(t=>(t.extra*1000).toFixed(3))}ms`;
if(native)h+=`　追加1回 ${pair(t=>(t.next_seconds*1000).toFixed(3))}ms　比較のための複製 ${pair(t=>(t.copy*1000).toFixed(3))}msは除外`;
h+='</p><p>配分型の全標本での判定　対通常：'+decision(r.fail)+(native?' ／ 対追加1回：'+decision(r.against_next):'')+'</p></section>'}
document.querySelector('main').innerHTML=h}
document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    packed=json.dumps(collect(a.root),allow_nan=False,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    a.output.write_text(PAGE.replace('DATA',packed),encoding='utf-8')
