"""Display the successive effects of two post-training rules at matched iteration counts."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_report import validate
from ordered_train import load
from pure_horizon import ORDER,SHORT,comparison,plan
from screen import checksum


def collect(root):
    out=[]
    for c in ORDER:
        d=load(root/f'pure-horizon-{c}.json')
        _,_,_,steps,seed=plan(c)
        path=root/('balance-clock-F.json' if c=='F' else f'balance-deep-{c}.json')
        ctl=load(path)
        validate(d,seed)
        bank=d['bank']
        if (d['source']!=checksum(path) or d['case']!=c or len({bank['seed'],*(r['seed'] for r in d['training'])})!=3 or
                any(bank[k]!=ctl['bank'][k] for k in ('seed','binary','sha256','threads','eval_boards','eval_seed')) or
                any(d['paired'][k]!=v for k,v in ctl['paired'].items())):
            raise ValueError('different control, learner or evaluation')
        profiles=[]
        for g,t,prior in zip('ab',d['training'],ctl['training'],strict=True):
            if (t['seed']!=prior['seed'] or t['steps']!=steps or t['pure']['source']!=prior['original' if c=='F' else 'before'] or
                    t['pure']['local']>1e-10 or t['both']['largest_shift']>1e-10):
                raise ValueError('different starting policy or action totals')
            profiles.extend([t['pure']['after'],t['both']['after']])
            if c in SHORT:
                p=root/SHORT[c][2]
                old=load(p)['training']['ab'.index(g)]
                edit=old['meta'] if c=='B' else old['edits']['pure']
                e=t['early']
                if (e['record']!=checksum(p) or e['steps']!=old['steps'] or old['seed']!=t['seed'] or
                        e['before']!=edit['source'] or e['after']!=edit['after']):
                    raise ValueError('unmatched early sample')
                profiles.extend([e['before'],e['after']])
            if c=='F':
                tm=load(root/f'pure-horizon-F-{g}-time.json')
                if (tm['pure']!=t['pure']['after'] or tm['original']!=prior['original'] or tm['seed']!=t['seed'] or
                        tm['extra']!=prior['next_seconds'] or min(tm['seconds'],tm['extra'],tm['save'])<=0 or tm['error']>1e-10):
                    raise ValueError('measured a different source, strategy or iteration')
                t['cost']=tm
        tests={k:comparison(d,'all',k) for k in ('pure','both','adjusted')}
        tests['increment']=comparison(d,'adjusted','both')
        if c in SHORT:
            tests['short']=comparison(d,'early','early_pure')
        if c=='F':
            tests.update({f'next_{k}':comparison(d,'following',k) for k in ('pure','both')})
        if tests!=d['fail'] or profiles!=bank['profiles']:
            raise ValueError('incorrect metric comparison or strategy identity')
        if c=='F':
            result=load(root/'pure-horizon-cost.json')
            if result['source']!=checksum(root/'pure-horizon-F.json'):
                raise ValueError('different combined strategy')
            for t,cost in zip(d['training'],result['measurements'],strict=True):
                tm=t['cost']
                if (cost['seed']!=t['seed'] or cost['error']>1e-10 or cost['next_seconds']!=tm['extra'] or
                        cost['total']!=cost['elapsed']+tm['seconds']+tm['save']):
                    raise ValueError('inconsistent timing')
                tm['combined']=cost['total']
        out.append(d)
        print(c,d['fail'])
    return out


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>長期学習での効果と次の1反復</title>
<style>body{max-width:1100px;margin:auto;padding:14px;color:#193948;font:15px/1.5 system-ui}a{color:#075e90}h1{font-size:1.5rem}h2{font-size:1.15rem}label{display:inline-block;margin:4px 14px 5px 0}select{font:inherit;padding:3px}p{margin:9px 0}section{border-top:1px solid #bdd0da;margin-top:14px}div{overflow:auto}table{white-space:nowrap;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:right;border-bottom:1px solid #d4e1e6;padding:5px 7px}td:first-child,th:first-child{text-align:left}th{background:#ebf5f7}.down{color:#066653}.up{color:#953115}summary{cursor:pointer}details{margin-top:10px}</style>
<a href="./">進捗とLarge</a>　<a href="study105.html">相殺</a>　<a href="study96.html">配分型</a>
<h1>反復を増やしても、補正の効果は残るか</h1>
<p>「相殺」は正の後悔が1つだけの応答を最終反復の重み4倍で補正。「配分型」は全手番で平均戦略を強調し、各手番で元の到達量に合わせます。「併用」は相殺の後で配分型を実行。後者2つは初手も変えます。</p>
<label>比較 <select id="type"><option value="all">全条件</option><option value="short">短期と長期</option><option value="long">長期だけ</option><option value="step">追加1反復</option></select></label>
<label>学習 <select id="g"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>採点 <select id="d"><option value="-1">両組</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="f"><option value="same">本人の元</option><option value="other">別学習の元</option></select></label>
<label>比較先 <select id="ref"><option value="all">通常</option><option value="adjusted">配分型</option></select></label>
<p>単位bb。NashConvとHeldは1人あたり。固定絶対差はOpen−Foldの絶対値、偏りは席別符号平均の絶対値。長期学習の通常版で手を固定し、短期にも同じ手を使用。追加1反復では80回で固定。短期の相殺は短期の元と比較し、他は選択した比較先より小さい値を緑、大きい値を赤で表示（符号を除く）。</p>
<main></main><script>const data=DATA,get=k=>document.getElementById(k).value,avg=x=>x.reduce((a,b)=>a+b)/x.length,title={A:'4人150bb',V:'4人150bb・別学習',U:'3人150bb',B:'3人100bb',F:'3人100bb・2.5bb Open'},labels={early:'短期・元',early_pure:'短期・相殺',all:'通常',pure:'相殺',adjusted:'配分型',both:'併用',following:'次の1反復'},test={pure:'相殺',adjusted:'配分型',both:'併用',increment:'併用 対 配分型',short:'短期・相殺',next_pure:'相殺 対 次の1反復',next_both:'併用 対 次の1反復'};
function render(){const type=get('type'),g=+get('g'),d=+get('d'),other=get('f')==='other';let html='';for(const x of data){const next=x.case==='F',early=!!x.paired.early;if(type==='step'&&!next||type==='long'&&next||type==='short'&&!early)continue;const train=x.training.filter((_,i)=>g<0||i===g),n=train[0].steps;html+=`<section><h2>${title[x.case]} ｜ ${early&&type!=='long'?train[0].early.steps+'→':''}${n}${next?'→81':''}反復　<a target="_blank" rel="noopener" href="horizon-${x.case}.html">実レンジ・差分</a></h2><p>学習 ${train.map(t=>t.seed).join(' / ')}、継続先 ${x.bank.seed}、各${x.bank.eval_boards}ボード。</p><div><table><tr><th>方式</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>偏り</th></tr>`;const calc=m=>{const rows=x.paired[m].filter(r=>(g<0||r.learner===g)&&(d<0||r.draw===x.bank.eval_seed+d));return ['conv','held','absolute','signed','bias'].map((k,i)=>avg(rows.map(t=>(other&&i>=2?t.other:t)[k])))};for(const [m,name] of Object.entries(labels)){if(!x.paired[m]||type==='long'&&m.startsWith('early'))continue;const ref=calc(m.startsWith('early')?'early':get('ref'));html+=`<tr><td>${name}</td>`+calc(m).map((v,i)=>`<td class="${i===3||v===ref[i]?'':v<ref[i]?'down':'up'}">${v.toFixed(7)}</td>`).join('')+'</tr>'}html+='</table></div>';
if(next){const ms=k=>train.map(t=>(t.cost[k]*1000).toFixed(3)).join(' / ');html+=`<p>相殺だけの計算 ${ms('seconds')}ms、保存 ${ms('save')}ms。併用はファイルの再読込・再保存まで含めて ${ms('combined')}ms、追加1反復は ${ms('extra')}ms。同じ開始戦略で別々に測った所要時間です。起動と採点は除外。</p>`}html+='<details><summary>全標本で未達の指標</summary>'+Object.entries(x.fail).map(([k,v])=>`<p>${test[k]}：${v.join('・')||'なし'}</p>`).join('')+'</details></section>'}document.querySelector('main').innerHTML=html}document.addEventListener('change',render);render()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    packed=json.dumps(collect(a.records),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    a.output.write_text(HTML.replace('DATA',packed),encoding='utf-8')
