"""Audit peer interventions and browse RFI signs, using both draws at each continuation."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from compare import CLASSES
from joint_export import PATHS,SEEDS
from ordered_report import validate
from ordered_train import load
from pure_horizon import comparison
from screen import checksum


def sign(pair):
    return int(min(pair)>0)-int(max(pair)<0)


def checks(records):
    data={}
    old=load(records/'joint-rfi.json')
    for c in 'IBA':
        path=records/f'joint-export-{c}.json'
        src=load(path)
        info=load(records/f'joint-swap-{c}.json')
        if info['case']!=c or info['source']!=checksum(path) or old[c]['source']!=info['source']:
            raise ValueError('different source')
        bank=src['bank']
        data[c]=dict(seeds=[t['seed'] for t in src['training']],base=bank['seed'],hands=info['hands'],panels={})
        for kind in ('base','three','peer'):
            r=src if kind=='base' else info['arms'][kind]
            validate(dict(r,bank=bank,training=src['training']),SEEDS[c][1])
            if kind!='base':
                if r['fail']!={m:comparison(r,m,'both') for m in ('all','following')}:
                    raise ValueError('changed comparison')
                for i,q in enumerate(r['audit']):
                    t=src['training'][1-i]
                    a=q['receipt']
                    manifest=q['manifest']
                    target={'frozen-tables.bin'}
                    prefix=f"prefix-{manifest['first']}.json"
                    if kind=='peer':
                        target.update((prefix,'hu-all.bin.zst'))
                        if a['sha256'][prefix]!=t['prefix']:
                            raise ValueError('wrong peer prefix')
                    if (manifest['peer_seed']!=t['seed'] or manifest['peer_steps']!=t['steps']+1 or manifest['seed']!=bank['seed'] or
                            any(a[k]!=bank[k] for k in ('eval_seed','threads','eval_boards','binary')) or
                            a['profiles']!=[src['training'][i]['profiles'][k] for k in PATHS] or a['sha256']['frozen-tables.bin']!=t['frozen'] or
                            set(manifest['changed'])!=target or {key for key,v in bank['sha256'].items() if a['sha256'][key]!=v}!=target):
                        raise ValueError('intervention not isolated')
            data[c]['panels'][kind]=r['paired']
            print(c,kind,[round(r['summary'][k]['conv'],6) for k in PATHS],r['fail'])
        weights=[]
        for i,(rows,t) in enumerate(zip(info['hands'],old[c]['learners'],strict=True)):
            for row,x in zip(rows,t['same']['hands'],strict=True):
                row['hand']=CLASSES[row['hand']]
                if (any(row[f]!=x[f] for f in ('hand','seat','weight')) or
                        any(row['base'][k]!=[x[k]['first'],x[k]['second']] for k in PATHS)):
                    raise ValueError('unmatched hands')
                row['open']={k:x[k]['open'] for k in PATHS}
            total=sum(t['weight'] for t in rows)
            for kind in ('base','three','peer'):
                for k in PATHS:
                    for j in range(2):
                        paired=data[c]['panels'][kind][k]
                        q,=[m for m in paired if m['learner']==i and m['draw']==bank['eval_seed']+j]
                        signed=sum(y['weight']*y[kind][k][j] for y in rows)/total
                        absolute=sum(y['weight']*abs(y[kind][k][j]) for y in rows)/total
                        if max(abs(signed-q['signed']),abs(absolute-q['absolute']))>1e-12:
                            raise ValueError('prices did not recover original')
            weight=lambda pred:sum(t['weight'] for t in rows if pred(*[sign(t[k]['both']) for k in ('base','three','peer')]))/total
            weights.append([weight(lambda x,y,z:x!=0),weight(lambda x,y,z:x==z!=0),weight(lambda x,y,z:x*z<0),
                            weight(lambda x,y,z:x==y==z!=0)])
        print('stable, same, reversed, all',c,[round(mean(t),5) for t in zip(*weights)])
    return data


HTML='''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>継続先による違い</title>
<style>body{margin:auto;max-width:1110px;font:15px/1.55 system-ui;padding:14px;color:#143949}a{color:#00547e}h1{font-size:1.5rem}h2{font-size:1.2rem}label{display:inline-block;margin-right:12px;margin-bottom:5px}select{font:inherit;padding:3px}p{margin:8px 0}div{overflow:auto}table{white-space:nowrap;border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{border-bottom:1px solid #d3e1ea;text-align:right;padding:4px 6px}th{background:#e8f3f9}td:first-child,th:first-child{text-align:left}thead{position:sticky;top:0}.neg{color:#903412}.pos{color:#006258}#hands{max-height:465px}</style>
<a href="./">進捗とLarge</a>　<a href="study108.html">追加1反復</a>　<a href="study109.html">初手の判断</a>　<a id="link" target="_blank" rel="noopener">実レンジと差分</a>
<h1>同じPFとボード組でポストフロップを替えると何が残るか</h1>
<p>「元」は従来の独立な継続先。「3人表のみ」は3人でのポストフロップの表だけをもう一方の学習から移植。「両方」はHUとそのカード分類も同じ相手の学習に変更。3方式ともプリフロップは変えません。</p>
<label>木 <select id="c"><option value="I">3人80bb Ante</option><option value="B">3人100bb</option><option value="A">4人150bb Ante</option></select></label>
<label>学習 <select id="l"><option value="-1">2学習平均</option><option value="0">1</option><option value="1">2</option></select></label>
<label>固定手 <select id="f"><option value="same">本人の通常</option><option value="other">別学習の通常</option></select></label>
<p id="peer"></p><div id="summary"></div><p>単位bb、NashConvとHeldは1人あたり。固定手の絶対差、符号、席別の偏りはOpen−Fold。各ボード組の指標を平均。別学習で手を固定すると、変更先を学習した側の手で評価するため独立な第3の標本ではありません。</p>
<h2>両組一致した手の符号は残るか</h2>
<label>戦略 <select id="m"><option value="both">併用</option><option value="following">追加1反復</option><option value="all">通常</option></select></label>
<label>元→両方 <select id="sign"><option value="any">全て</option><option value="neg">両方で両組とも負</option><option value="pos">両方で両組とも正</option><option value="rev">符号反転</option><option value="stay">元と両方で同符号</option><option value="all">3条件で同符号</option></select></label>
<label>順序 <select id="sort"><option value="change">元→両方の変化大</option><option value="low">元のEVが低い</option><option value="high">元のEVが高い</option><option value="hu">HU変更の差が大</option></select></label>
<p id="count"></p><div id="hands"></div><p>手別は本人の通常で固定し、EVはOpen−Fold。符号は各継続先の2組が同符号の場合のみ。割合はコンボ数と混合度による重みで学習ごとに計算してから平均。学習・分類・抽象化が変われば結果が異なる可能性があります。</p>
<script>const data=DATA,el=k=>document.getElementById(k),v=k=>el(k).value,seat=['BTN','SB','BB','CO'],avg=a=>a.reduce((z,r)=>z+r,0)/a.length,pct=x=>(x*100).toFixed(2)+'%',num=x=>x.toFixed(6),pair=a=>a.map(x=>`<td class="${x>0?'pos':'neg'}">${num(x)}</td>`).join(''),table=(h,rows)=>'<table><thead><tr>'+h.split('/').map(k=>`<th>${k}</th>`).join('')+'</tr></thead><tbody>'+rows+'</tbody></table>',sign=x=>Math.min(...x)>0?1:Math.max(...x)<0?-1:0;
function show(){const c=v('c'),x=data[c],ls=[0,1].filter(j=>+v('l')<0||+v('l')===j),other=v('f')==='other',m=v('m'),f=v('sign');el('peer').innerText='元 '+x.base+' ｜ PF→変更先 '+ls.map(i=>x.seeds[i]+'→'+x.seeds[1-i]).join(' / ');el('link').href=`joint-${c}.html`;let html='';for(const [k,name] of Object.entries({base:'元',three:'3人表のみ',peer:'両方'})){for(const [a,title] of Object.entries({all:'通常',both:'併用',following:'追加1反復'})){const rs=x.panels[k][a].filter(r=>ls.includes(r.learner));html+=`<tr><td>${name}</td><td>${title}</td>`+['conv','held','absolute','signed','bias'].map((q,i)=>`<td>${num(avg(rs.map(r=>(other&&i>=2?r.other:r)[q])))}</td>`).join('')+'</tr>'}}el('summary').innerHTML=table('継続先/戦略/NashConv/Held/固定絶対差/符号/偏り',html);
let rows=[],base=0,both=0,rev=0,weight=0;for(const i of ls){const total=x.hands[i].reduce((z,t)=>z+t.weight,0);for(const t of x.hands[i]){const p=t.base[m],q=t.three[m],r=t.peer[m],a=sign(p),b=sign(q),d=sign(r),w=t.weight/total/ls.length;base+=a?w:0;both+=a*d>0?w:0;rev+=a*d<0?w:0;if(!({any:true,neg:d<0,pos:d>0,rev:a*d<0,stay:a*d>0,all:a*d>0&&b===a})[f])continue;weight+=w;rows.push({change:Math.abs(avg(r)-avg(p)),low:-avg(p),high:avg(p),hu:Math.abs(avg(r)-avg(q)),html:`<tr><td>${x.seeds[i]}</td><td>${seat[t.seat]}</td><td>${t.hand}</td><td>${pct(t.open[m])}</td>${pair(p)}${pair(q)}${pair(r)}</tr>`})}}
rows.sort((a,b)=>b[v('sort')]-a[v('sort')]);el('count').innerText=`元で両組一致 ${pct(base)}、両方に替えても同符号 ${pct(both)}、反転 ${pct(rev)} ｜ 表示 ${rows.length}件（${pct(weight)}）`;el('hands').innerHTML=table('学習/席/手/Open/元1/元2/3人表1/3人表2/両方1/両方2',rows.map(r=>r.html).join(''));el('hands').scrollTop=0}document.addEventListener('change',show);show()</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    doc=checks(args.records)
    args.out.write_text(HTML.replace('DATA',json.dumps(doc,allow_nan=False,separators=(',',':'))),encoding='utf-8')
