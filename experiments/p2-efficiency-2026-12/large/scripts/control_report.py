"""Report the complete 24-board control and diagnose RFI reversal without equating local and game-wide loss."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_train import load
from screen import checksum
from six_effect import summarize
from confirmed_local import CATEGORIES


def collect(root):
    x=load(root/'six-control.json')
    if x['seeds']!=[71400,71510] or any(checksum(root/k)!=v for k,v in x['sources'].items()):
        raise ValueError('different inputs')
    for k,agg in x['summary'].items():
        for m,t in agg.items():
            if t!=summarize(x['data'],k,m):
                raise ValueError('different aggregate')
    y=load(root/'confirmed-local.json')
    for c,r in y.items():
        src=root/f'confirmed-rfi-{c}.json'
        if checksum(src)!=r['source']:
            raise ValueError('different transfer')
        for record,t in zip(r['learners'],load(src)['training'],strict=True):
            if record['seed']!=t['seed'] or record['seats'].keys()!=t['seats'].keys():
                raise ValueError('different learner')
            for s,detail in record['seats'].items():
                groups=detail['groups']
                if (set(groups)!=set(CATEGORIES) or sum(g['count'] for g in groups.values())!=169 or
                        169-groups['rest']['count']!=len(t['seats'][s]['changes'])):
                    raise ValueError('different support')
                for g in groups.values():
                    if abs(g['after']-g['original']-g['direct']-g['price']-g['switch'])>1e-12:
                        raise ValueError('unclosed local change')
    return dict(control=x['data'],local=y)


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>6人・同じ24ボードの追試</title>
<style>body{margin:auto;max-width:1100px;padding:14px;font:15px/1.52 system-ui;color:#17364c}h1{font-size:1.48rem}h2{font-size:1.15rem}label{display:inline-block;margin:3px 10px 5px 0}a{color:#005884}select{font:inherit;padding:3px}p{margin:7px 0}div{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{text-align:right;border-bottom:1px solid #d6e2e8;padding:4px 6px}td:first-child,th:first-child{text-align:left}th{background:#e9f4f8}.up{color:#953111}.down{color:#005e49}</style>
<a href="./">進捗とLarge</a>　<a target="_blank" rel="noopener" href="six-combined-a.html">1603の実レンジ</a>　<a target="_blank" rel="noopener" href="six-combined-b.html">1613の実レンジ</a>　<a href="study113.html">8ボードの比較</a>
<h1>6人・通常と併用を各24ボードで再評価</h1>
<p>学習1603は71400／71401、1613は71510／71511。継続先1623と各32反復のPFは前と同じです。新規に採点したのは不足していた1613の通常のみ。単位bb。低下は緑、上昇は赤（符号を除く）。</p>
<label>学習 <select id="l"><option value="-1">平均</option><option value="0">1603</option><option value="1">1613</option></select></label>
<label>採点 <select id="d"><option value="-1">平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<label>採点式 <select id="m"><option value="current">現行条件</option><option value="anchor">既知平均1点</option><option value="unit">傾き1</option><option value="lab">旧研究版</option></select></label>
<div id="main"></div><p>NashConvとHeldは1人あたり。絶対差・符号・偏りは通常で10〜90%混合する手。別の絶対差・偏りはもう一方の学習で選んだ固定手を使用。</p><div id="by"></div>
<h2>別の比較：併用から初手を反転したときの損失の内訳</h2>
<p><a href="study115.html">反転の実レンジと全体指標</a>　初手だけOpenかFoldかを片方で選び、もう片方で採点。通常のコンボ比で169クラスを重み付けし、2組を入れ替えて平均。前の席が降りる確率やブロックは含めません。上の選択には連動しません。</p>
<label>木 <select id="c"><option value="G">6人150bb</option><option value="A">4人150bb</option><option value="B">3人100bb</option><option value="I">3人80bb</option><option value="D">3人40bb</option></select></label>
<label>集計 <select id="f"><option value="all">全手</option><option value="single">初回だけ</option><option value="revisited">再訪</option><option value="rest">変更なし</option></select></label>
<div id="diag"></div><p>「初回だけ」は増やした行動を第一passで最初の一様戦略以外に使っていない手。「再訪」はそれ以外の変更手。直接は併用の価格固定での変化。価格、選び直しの順に加えると初手の局所差になります。最後の席逸脱差は全手・全経路での別指標です。</p>
<script>const x=DATA,el=k=>document.getElementById(k),v=k=>el(k).value,avg=a=>a.reduce((s,t)=>s+t,0)/a.length,seat=['BTN','SB','BB','UTG','HJ','CO'],cell=(a,b=a)=>`<td class="${a<b?'down':a>b?'up':''}">${a.toFixed(7)}</td>`,table=(h,b)=>'<table><thead><tr>'+h.split('/').map(t=>`<th>${t}</th>`).join('')+'</tr></thead><tbody>'+b+'</tbody></table>';
function show(){const rows=m=>x.control.filter((t,i)=>+v('l')<0||i===+v('l')).flatMap(t=>t[m].filter((q,j)=>+v('d')<0||j===+v('d')).map(z=>z[v('m')])),value=(m,k)=>avg(rows(m).map(r=>r[k]));let html='';for(const [m,title] of [['all','通常'],['both','併用']])html+=`<tr><td>${title}</td>`+['conv','held','absolute','signed','bias','other_abs','other_bias'].map(k=>cell(value(m,k),k==='signed'?undefined:value('all',k))).join('')+`<td>${Math.max(...rows(m).map(t=>t.worst)).toFixed(2)}</td></tr>`;el('main').innerHTML=table('方式/NashConv/Held/絶対差/符号/偏り/別の絶対差/別の偏り/最大絶対EV',html);
html='';for(const i of [3,4,5,0,1,2]){const gain=(m,k)=>avg(rows(m).map(t=>t[k][i])),signed=m=>avg(rows(m).map(t=>t.seat[i].signed));html+=`<tr><td>${seat[i]}</td>`+cell(gain('all','gains'))+cell(gain('both','gains'),gain('all','gains'))+cell(gain('both','gains')-gain('all','gains'),0)+cell(gain('both','held_gains')-gain('all','held_gains'),0)+(i===1||i===2?'<td colspan="2">―</td>':cell(signed('all'))+cell(signed('both')))+'</tr>'}el('by').innerHTML=table('席/通常の逸脱/併用の逸脱/逸脱差/Held差/符号 通常/併用',html);
html='';for(const l of x.local[v('c')].learners)for(const [s,t]of Object.entries(l.seats)){const groups=v('f')==='all'?Object.values(t.groups):[t.groups[v('f')]],sum=k=>groups.reduce((q,z)=>q+z[k],0);html+=`<tr><td>${l.seed}</td><td>${seat[s]}</td><td>${sum('count')}</td>`+['direct','price','switch'].map(k=>cell(sum(k),0)).join('')+cell(sum('after')-sum('original'),0)+cell(t.gain_change,0)+'</tr>'}el('diag').innerHTML=table('学習/席/手数/直接/価格/選び直し/局所差/席逸脱差',html)}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    args.out.write_text(HTML.replace('DATA',json.dumps(collect(args.root),allow_nan=False,separators=(',',':'))),encoding='utf-8')
