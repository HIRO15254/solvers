"""Verify bank identity, hand weights and same-volume controls before showing the matched comparisons."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from common_transfer import CASES,FIELDS,LONG,checksum,load


KEYS=('binary','threads','sha256','eval_seed','eval_boards')


def checked(root,c):
    files=root/f'common-parts-{c}.json'
    runs=load(files)
    scored=load(root/f'common-grade-{c}.json')
    prices=scored['prices']
    panel=scored['panel']
    if (scored['exports']!=checksum(files) or len(runs)!=2 or
            any(max(t[k] for k in ('match_error','drift','overshoot'))>1e-10 for t in runs) or
            any(not 0<t['volume'][2]<min(t['volume'][:2]) for t in runs)):
        raise ValueError('unbalanced transfers')
    if c in LONG:
        source=root/f'long-cross-{c}.json'
        panel['control']=load(source)['matrix']['240']['240']['240']['following']
        for study,m in [('project','first'),('mature','allocate')]:
            prior=load(root/f'{study}-grade-{c}.json')
            records=root/f'{study}-parts-{c}.json'
            if (prior['source']!=checksum(source) or prior['exports']!=checksum(records) or
                    [t[m] for t in load(records)]!=[r[m] for r in runs] or any(prior['prices'][k]!=prices[k] for k in KEYS)):
                raise ValueError('long replay mismatch')
            panel[m]=prior['panel'][m]
    else:
        source=root/f'ahead-flow-{c}.json'
        ref=load(source)
        prior=load(root/f'split-native-grade-{c}.json')
        if prior['ref']!=checksum(source) or any(prior['prices'][k]!=prices[k] or ref['bank'][k]!=prices[k] for k in KEYS):
            raise ValueError('short replay mismatch')
        panel.update(control=ref['paired']['following'],first=prior['rows'],allocate=ref['paired']['ahead'])
    if scored['source']!=checksum(source) or len(panel['control'])!=4:
        raise ValueError('different source')
    for m,records in panel.items():
        for i,(v,b) in enumerate(zip(records,panel['control'],strict=True)):
            if (v['learner']!=i//2 or v['draw']!=prices['eval_seed']+i%2 or set(v['seat'])!=set(b['seat']) or
                    any(x[k]!=b['seat'][s][k] for s,x in v['seat'].items() for k in ('weight','classes'))):
                raise ValueError('unmatched draws or hand lists')
            for k in ('signed','absolute','bias'):
                items=v['seat'].values()
                avg=sum(x['weight']*(abs(x['signed']) if k=='bias' else x[k]) for x in items)/sum(x['weight'] for x in items)
                if abs(avg-v[k])>1e-12:
                    raise ValueError('wrong cohort weight')
        if m!='agree':
            pairs=list(zip(panel['agree'],records,strict=True))
            print('AGREE',c,m,[(round(mean(a[k]-b[k] for a,b in pairs),7),sum(a[k]<b[k] for a,b in pairs)) for k in FIELDS[:-1]])
    return dict(runs=runs,boards=prices['eval_boards'],panel=panel)


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>共通移動と同量の縮小</title>
<style>body{font:15px/1.55 system-ui;max-width:1070px;margin:auto;padding:16px;color:#1e3a4c}a{color:#095e8a}h1{font-size:1.52rem}h2{font-size:1.13rem;margin-bottom:5px}label{display:inline-block;margin:4px 10px 4px 0}select{font:inherit;padding:4px}div{overflow:auto}table{width:100%;white-space:nowrap;font-variant-numeric:tabular-nums;border-collapse:collapse}th,td{text-align:right;padding:4px 7px;border-bottom:1px solid #d8e5ef}th{background:#eaf4fa}th:first-child,td:first-child{text-align:left}p{margin:8px 0}.good{color:#006238}.bad{color:#a33711}</style>
<a href="./">進捗とLarge</a>　<a href="study161.html">長期の二期間補正</a>　<a href="study163.html">短期の二期間補正</a>
<h1>2方式で増減が一致した分だけを動かすとどうなるか</h1>
<p>同じ手・行動で二期間補正と配分型の動きが重なる分を取り、逆向きに交換できる分だけ残します。対照は手番ごとに配分型を同じ移動量に縮小。どちらも通常戦略の本人到達で行動別コンボ総量を維持します。</p>
<label>比較元 <select id="base"><option value="scaled">同量縮小</option><option value="control">通常</option><option value="allocate">配分型</option><option value="first">二期間補正</option></select></label>
<h2>共通移動 − 比較元（各2学習×2組の平均、bb）</h2><div id="summary"></div>
<p>括弧は低下した組の数。緑は低下、赤は上昇。NashConv・Heldは1席あたり。Heldは別標本の推定値で、個々の値が負になる場合があります。2組は同じ学習の再採点であり、独立な4学習ではありません。</p>
<label>木 <select id="tree"><option value="B">3人100bb・241回</option><option value="I">3人80bb Ante・241回</option><option value="N3">3人60bb・81回</option><option value="N4">4人120bb Ante・57回</option></select></label><label>学習 <select id="learner"><option value="-1">両方</option><option value="0">学習1</option><option value="1">学習2</option></select></label><label>ボード <select id="draw"><option value="-1">2組平均</option><option value="0">組1</option><option value="1">組2</option></select></label>
<p id="info"></p><div id="score"></div>
<p>固定手は独立継続先の通常RFIで10〜90%混合する手。符号はOpen−Fold。偏りは各席の符号平均の絶対値を重み付け。通常は同じ回数の未補正PFです。</p>
<h2>実レンジと手番別の移動量の合計</h2><div id="volume"></div>
<p>手番をまたいだ延べコンボ。相手到達は掛けていません。「抽出」はPythonの共通部分の計算のみ。「全体」は既存の2候補からの読込・出力2本・検算込みで、学習時間や元候補の生成時間を含みません。</p>
<script>const z=DATA,el=id=>document.getElementById(id),get=id=>el(id).value,avg=a=>a.reduce((s,v)=>s+v,0)/a.length,keys=['conv','held','absolute','bias'],names={control:'通常',allocate:'配分型',first:'二期間補正',scaled:'同量縮小',agree:'共通移動'},cell=(n,b=n,s='')=>`<td class="${n<b?'good':n>b?'bad':''}">${n.toFixed(7)}${s}</td>`,table=(id,h,rows)=>el(id).innerHTML='<table><thead><tr>'+h.split('/').map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+rows+'</tbody></table>';
function paint(){const base=get('base'),tree=get('tree'),l=+get('learner'),d=+get('draw'),t=z[tree],choose=(_,i)=>l<0||i===l,sel=m=>t.panel[m].filter(v=>(l<0||v.learner===l)&&(d<0||v.draw===t.panel.control[d].draw)),value=(m,k)=>avg(sel(m).map(r=>r[k]));
table('summary','木/NashConv/Held/固定絶対差/偏り',[...el('tree').options].map(o=>{const a=z[o.value].panel;return `<tr><td>${o.text}</td>`+keys.map(k=>{const x=a.agree.map((v,i)=>v[k]-a[base][i][k]);return cell(avg(x),0,` (${x.filter(v=>v<0).length}/4)`)}).join('')+'</tr>'}).join(''));
el('info').textContent=`採点 ${[...new Set(sel('control').map(r=>r.draw))].join('・')} 各${t.boards}ボード。固定手 ${Object.entries(t.panel.control[0].seat).map(([s,v])=>['BTN','SB','BB','CO'][s]+' '+v.classes.length).join('、')}。`;
table('score','方式/NashConv/Held/固定絶対差/偏り/符号',Object.entries(names).map(([m,n])=>`<tr><td>${n}</td>`+[...keys,'signed'].map(k=>cell(value(m,k),k==='signed'?undefined:value(base,k))).join('')+'</tr>').join(''));
table('volume','学習/変更判断/二期間/配分型/共通＝縮小/抽出 ms/全体 ms',t.runs.map((r,i)=>choose(r,i)?`<tr><td><a href="study167-${tree}-${'ab'[i]}.html" target="_blank" rel="noopener">${r.seed} 実レンジ</a></td><td>${r.changed} / ${r.nodes}</td>`+[...r.volume,r.seconds*1000,r.wall*1000].map(x=>`<td>${x.toFixed(3)}</td>`).join('')+'</tr>':'').join(''))}
document.addEventListener('change',paint);paint()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    results={c:checked(a.records,c) for c in CASES}
    a.output.write_text(PAGE.replace('DATA',json.dumps(results,allow_nan=False,separators=(',',':'))),encoding='utf-8')
