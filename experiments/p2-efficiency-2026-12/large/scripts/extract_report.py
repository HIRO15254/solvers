"""Build the local training-only policy extraction scorecard."""
import argparse
import json
from pathlib import Path


def panel(root,n,hold):
    data={}
    for slug in ('late','balance','response'):
        src=root/f"open-{slug}{'-holdout' if hold else ''}-{n}.json"
        record=json.loads(src.read_bytes())
        for trial,item in record['changes'].items():
            g,_,mode=trial.partition('-')
            mode=mode or 'late'
            control=data.setdefault('ref',{}).setdefault(g,dict(seconds=0,training=item['training'],
                                    before=item['before'],signals=item['signals'],steps=item['steps'],seed=item['seed']))
            if any(control[k]!=item[k] for k in ('training','before','signals','steps','seed')):
                raise ValueError('inconsistent training endpoint')
            data.setdefault(mode,{})[g]=dict(seconds=item['seconds'],training=item['training'])
        for bank,b in record['banks'].items():
            for name,rows in b['paired'].items():
                g,mode=name.split('/')[0].split('-')
                if data[mode][g].setdefault(bank,rows)!=rows:
                    raise ValueError('mismatched control scores')
                if [r['seed'] for r in rows]!=[b['eval_seed'],b['eval_seed']+1]:
                    raise ValueError('mismatched draws')
    split=root/f"open-split{'-holdout' if hold else ''}-{n}.json"
    if split.exists():
        record=json.loads(split.read_bytes())
        for g in 'ab':
            if record['changes'][g]['ref']!=data['ref'][g]['before']:
                raise ValueError('split control mismatch')
            for mode in ('last','middle'):
                data.setdefault(mode,{})[g]={b:r['paired'][f'{g}-{mode}/all'] for b,r in record['banks'].items()}
    return data


def extra(root,n):
    d=json.loads((root/f'open-extra-{n}.json').read_bytes())
    data={k:{} for k in ('ref','more','joint')}
    for g,c in d['changes'].items():
        for mode,group in data.items():
            record=c['controls']['more' if mode=='more' else 'ref']
            if record['steps']!=c['steps']+int(mode=='more'):
                raise ValueError('incorrect target iteration')
            r=group[g]=dict(steps=record['steps'],seed=c['seed'],training=record['time']['seconds'],
                            seconds=c['seconds'] if mode=='joint' else 0)
            for b,bank in d['banks'].items():
                r[b]=bank['paired'][f'{g}-{mode}/all']
    return data


PAGE='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>初手の入れ替えと各席の逸脱</title><style>body{max-width:1080px;margin:auto;padding:18px;color:#172f48;font:15px/1.6 system-ui}h1{font-size:1.35rem}h2{font-size:1.05rem}div{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:9px 0;font-variant-numeric:tabular-nums;white-space:nowrap}th,td{padding:6px;text-align:right;border-bottom:1px solid #dce5f1}th,td:first-child{background:#f0f5fc}td:first-child,th:first-child{text-align:left}a{color:#125b97}label{white-space:nowrap;margin-right:14px}select{font:inherit;padding:4px}small{color:#496480}p{margin:10px 0}</style>
<h1>追加学習なしで、初手の配分を変えた場合</h1>
<p>小規模な木での検証。8人の戦略には反映していません。緑は対照より改善、赤は悪化。単位はbb、符号は0に近いほど良好。</p>
<label>木 <select id="n"><option>4</option><option>3</option></select></label><label>学習 <select id="period"><option value="extra">追加1回と比較</option><option value="long">長期</option><option value="short">短期</option></select></label><label>学習seed <select id="seed"></select></label>
<label>継続先 <select id="bank"><option value="">両方</option><option>frozen</option><option>dense</option></select></label>
<label>固定混合 <select id="cohort"><option value="">同じ対照</option><option value="other">別の学習</option></select></label>
<main></main><p>直接：直近1/4の学習EVと最終後悔の差が同じ行動を推したら、その方向にOpen率を動かします。総量維持：Openの総コンボ数を保ちます。ランク維持：さらに各ランクの枚数を保ちます。</p>
<p>応答：3点Openにまだ誰もCallしていない初回のFold・Call・3betの配分を、各行動の総コンボ数を保って変更。併用：応答とOpen総量維持を組み合わせます。SBのCheckはそのままです。</p>
<small>対照と変更後は同じ学習・継続先・評価ボード。1学習×1継続先につき2標本で、8比較は独立な8学習ではありません。変換時間は保存データの読み書き込み、学習時間・独立採点とは別です。固定集合の切替はRFIのEVだけに影響します。</small>
<script>const data=DATA, el=id=>document.getElementById(id), val=id=>el(id).value;
function render(){const n=+val('n'),period=val('period'),t=data[period][n],old=val('seed');el('seed').innerHTML='<option value="">両方</option>'+['a','b'].map((g,i)=>`<option value="${g}">${({short:'AB',long:'CD',extra:'EF'})[period][i]}・${t.ref[g].seed}</option>`).join('');el('seed').value=old;
const G=old?[old]:['a','b'],B=val('bank')?[val('bank')]:['frozen','dense'],count=G.length*B.length*2,mean=a=>a.reduce((s,v)=>s+v,0)/a.length;
let first='',second='',base;for(const [key,label] of Object.entries({ref:'対照',more:'通常＋1回',late:'直接',mass:'総量維持',rank:'ランク維持',defense:'応答',last:'総量＋BB',middle:'総量＋BB以外',joint:'併用'})){
if(!t[key])continue;
const rows=G.flatMap(g=>B.flatMap(b=>t[key][g][b])),avg=fn=>mean(rows.map(fn)),co=r=>val('cohort')?r.independent:r;
const vals=[avg(r=>r.conv),avg(r=>r.held),avg(r=>r.worst),avg(r=>co(r).absolute),avg(r=>co(r).signed),avg(r=>r.gains[0]),avg(r=>r.gains[1]),avg(r=>r.gains[2])];if(n===4)vals.push(avg(r=>r.gains[3]));
if(key==='ref')base={rows,vals};const cells=vals.map((v,i)=>{const diff=Math.abs(v)-Math.abs(base.vals[i]);return `<td style="color:${Math.abs(diff)<5e-6?'inherit':diff<0?'#007254':'#b23921'}">${i===4&&v>=0?'+':''}${v.toFixed(5)}</td>`});
const ms=t[key].a.seconds===undefined?'—':(1000*mean(G.map(g=>t[key][g].seconds))).toFixed(0);
first+=`<tr><td>${label}</td>${cells.slice(0,5).join('')}<td>${key==='ref'?'—':rows.filter((r,i)=>r.conv<base.rows[i].conv).length+'/'+count}</td><td>${ms}</td></tr>`;
second+=`<tr><td>${label}</td>${cells.slice(5).join('')}</tr>`}
const link=(path,title)=>`<a href="${path}-${n}.html" target="_blank" rel="noopener">${title}</a>`;
const links=t.more?link('control','対照、追加1回、併用のレンジ'):[link('extract-'+period,'Openの4案'),link('response-'+period,'応答と併用'),t.last?link('split-'+period,'応答の席を限定'):''].join('　');
const timing=key=>`${t[key].a.steps}回・平均学習${mean(G.map(g=>t[key][g].training)).toFixed(2)}秒`;
document.querySelector('main').innerHTML=`<p>${timing('ref')}${t.more?' ／ '+timing('more'):''}　${links}</p><div><table><tr><th>配分</th><th>NashConv/人</th><th>Held/人</th><th>最大席</th><th>RFI絶対差</th><th>RFI符号</th><th>NC改善</th><th>変換ms</th></tr>${first}</table></div><h2>席別の逸脱</h2><div><table><tr><th>配分</th><th>BTN</th><th>SB</th><th>BB</th>${n===4?'<th>CO</th>':''}</tr>${second}</table></div>`}
document.addEventListener('change',render);render()</script></html>'''

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('dest',type=Path)
    args=parser.parse_args()
    panels={h:{n:panel(args.root,n,h=='long') for n in (3,4)} for h in ('short','long')}
    panels['extra']={n:extra(args.root,n) for n in (3,4)}
    args.dest.write_text(PAGE.replace('DATA',json.dumps(panels,allow_nan=False,separators=(',',':'))),encoding='utf-8')
