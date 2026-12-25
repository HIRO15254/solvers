"""Publish completed, independently repriced ordered-contraction cases only."""
from argparse import ArgumentParser
from dataclasses import asdict
import json
from pathlib import Path
from statistics import mean

from centered_run import BUDGET as CENTER_CAP, ARMS
from screen import checksum
from ordered_train import GAMES_TRAIN, BUDGET, MODES, load
from transfer_report import check


def collect(root):
    result = []
    for code, game in GAMES_TRAIN.items():
        trained = None
        for suffix in ('base','dense'):
            source = root/f'ordered-{code}-{suffix}.json'
            if not source.is_file():
                continue
            d = load(source)
            if d['game'] != asdict(game) or d['code'] != code or len(d['training']) != 2:
                raise ValueError('unexpected training condition')
            if suffix == 'dense' and trained != d['training']:
                raise ValueError('different training source for second bank')
            trained = d['training']
            if len({d['bank']['seed'], *(r['seed'] for r in trained)}) != 3:
                raise ValueError('shared training seed')
            hashes = []
            for r in trained:
                if len(r['endpoint']['sha256']) != 8 or r['budget'] != BUDGET[code]:
                    raise ValueError('unmatched endpoint')
                for mode in MODES:
                    t = r['runs'][mode]
                    if not t['seconds'] <= r['budget'] < t['next_seconds'] or not 0 < t['step'] < r['steps']:
                        raise ValueError('clock not bracketed')
                    hashes.append(t['strategy'])
            if hashes != d['bank']['profiles']:
                raise ValueError('different priced profiles')
            if bool(d['missing']) != (d['clock'] is None):
                raise ValueError('clock coverage mismatch')
            for name in ('common','clock'):
                if d[name] is not None:
                    validate(d[name],d['bank']['eval_seed'])
                    d[name]['fail'] = check(d[name],'expand')
            d['dense'] = suffix == 'dense'
            late = root/f'ordered-late-{code}-{suffix}.json'
            if late.is_file():
                x = load(late)
                if x['code'] != code or x['bank']['seed'] != d['bank']['seed'] or any(
                        x['bank'][k] != d['bank'][k] for k in ('sha256','eval_boards','eval_seed','binary')):
                    raise ValueError('changed environment in late comparison')
                profiles = []
                for a,b in zip(trained,x['training'],strict=True):
                    if (b['old_steps'] != a['steps'] or b['budget'] != a['runs']['all']['final']
                            or b['source'] != a['endpoint']['sha256']['pf-all.json']
                            or b['seed'] != a['seed'] or b['binary'] != a['binary']
                            or not b['clock']['seconds'] <= b['budget'] < b['clock']['next_seconds']):
                        raise ValueError('unmatched longer budget')
                    profiles.extend([b['source'], b['clock']['strategy']])
                if profiles != x['bank']['profiles']:
                    raise ValueError('wrong late comparison')
                validate(x,x['bank']['eval_seed'])
                for y,z in zip(x['paired']['all'],d['common']['paired']['all'],strict=True):
                    for u,v in ((y,z),(y['other'],z['other'])):
                        if {k:r['classes'] for k,r in u['seat'].items()} != {k:r['classes'] for k,r in v['seat'].items()}:
                            raise ValueError('different full-length cohorts')
                x['fail'] = check(x,'expand')
                drift = root/'ordered-drift.json'
                if drift.is_file():
                    split = load(drift)[f'{code}-{suffix}']
                    if split['source'] != checksum(late):
                        raise ValueError('mixed-hand decomposition for different prices')
                    x['split'] = split['paired']
                crossed = root/f'ordered-bb-{code}-{suffix}.json'
                if crossed.is_file():
                    z = load(crossed)
                    if z['source']!=checksum(late) or z['code']!=code or z['tag']!=suffix or any(
                            z['bank'][key]!=x['bank'][key] for key in ('binary','sha256','eval_seed','eval_boards','threads')):
                        raise ValueError('different prices for response swap')
                    if z['paired']['all']!=x['paired']['expand'] or z['paired']['prior']!=x['paired']['all']:
                        raise ValueError('response swap does not use original endpoints')
                    validate(z,x['bank']['eval_seed'])
                    z['fail']=check(z,'blend')
                    x['response']=z
                if suffix=='base':
                    attach_recovery(root,code,'late',x,late)
                d['late'] = x
            print(code, suffix, d['missing'], d['common']['fail'], [(r['runs']['all']['step'],r['runs']['expand']['step']) for r in trained])
            centered = root/f'centered-{code}-{suffix}.json'
            if centered.is_file():
                t = load(centered)
                if (t['source']!=checksum(source) or t['code']!=code or t['tag']!=suffix or
                    t['bank']['sha256']!=d['bank']['sha256'] or t['bank']['seed']!=d['bank']['seed'] or
                    t['bank']['eval_seed']==d['bank']['eval_seed'] or t['fail']!=check(t,'centered')):
                    raise ValueError('different centered training or continuation')
                profiles=[]
                for ref,r in zip(trained,t['training'],strict=True):
                    if (r['budget']!=CENTER_CAP[code] or ref['seed']!=r['seed'] or
                        r['runs']['all']['sha256']!=ref['endpoint']['sha256']):
                        raise ValueError('different centered control')
                    for mode,arm in ARMS.items():
                        u=r['runs'][mode]
                        if not u['seconds']<=r['budget']<u['next_seconds'] or u['arm']!=arm:
                            raise ValueError('bad centered training bracket')
                        profiles.append(u['strategy'])
                if profiles!=t['bank']['profiles']:
                    raise ValueError('unmatched centered PF')
                validate(t,t['bank']['eval_seed'])
                if suffix=='base':
                    attach_recovery(root,code,'centered',t,centered)
                    path=root/f'follow-{code}.json'
                    if path.is_file():
                        u=load(path)
                        if (u['code']!=code or u['source']!=checksum(centered)
                                or any(u['bank'][k]!=t['bank'][k] for k in ('binary','eval_seed','eval_boards','sha256'))
                                or [v['source'] for v in u['changes']]!=profiles
                                or [v['after'] for v in u['changes']]!=u['bank']['profiles']):
                            raise ValueError('different first-visit comparison')
                        validate(u,t['bank']['eval_seed'])
                        t['follow']=u
                        higher=root/'follow-holdout.json'
                        if code=='A' and higher.is_file():
                            h=load(higher)
                            expected=[p if i%2==0 else u['changes'][i]['after'] for i,p in enumerate(profiles)]
                            if (h['source']!=checksum(path) or h['bank']['profiles']!=expected
                                    or h['bank']['sha256']!=load(root/'ordered-A-dense.json')['bank']['sha256']
                                    or h['fail']!=check(h,'combined')):
                                raise ValueError('different follow-up holdout')
                            validate(h,h['bank']['eval_seed'])
                            t['holdout']=h
                d['centered']=t
            result.append(d)
    if not result:
        raise ValueError('no completed trials')
    return result


def attach_recovery(root,code,kind,panel,src):
    path=root/f'recover-{kind}-{code}.json'
    if not path.is_file():
        return
    x=load(path)
    if x['source']!=checksum(src) or len(x['samples'])!=4:
        raise ValueError('different downstream recovery study')
    for s in x['samples']:
        idx=s['learner']*2
        refs=panel['paired'][s['mode']][idx:idx+2]
        if any(abs(sum(r['gains'].values())-sum(v['expected'][i] for v in s['checks']))>1e-10
               for i,r in enumerate(refs)):
            raise ValueError('wrong gain reference')
        if any(abs(a-b)>1e-5 for v in s['checks'] for a,b in zip(v['br'],v['expected'],strict=True)):
            raise ValueError('wrong downstream recovery')
    panel['recovery']=x['samples']


def validate(d,seed):
    for mode in d['paired']:
        rows = d['paired'][mode]
        if [(v['learner'],v['draw']) for v in rows] != [(i,seed+j) for i in (0,1) for j in (0,1)]:
            raise ValueError('missing paired prices')
        for x,y in zip(rows,d['paired']['all'],strict=True):
            for left,right in ((x,y),(x['other'],y['other'])):
                if left['seat'].keys()!=right['seat'].keys() or any(
                        (v['classes'],v['weight']) != (right['seat'][s]['classes'],right['seat'][s]['weight'])
                        for s,v in left['seat'].items()):
                    raise ValueError('mixed hand set or weight changed')
        for key,value in d['summary'][mode].items():
            if key in ('other_abs','other_bias'):
                metric = 'absolute' if key == 'other_abs' else 'bias'
                v = mean(x['other'][metric] for x in rows)
            else:
                v = mean(x[key] for x in rows)
            if value != v:
                raise ValueError('summary mismatch')


HTML = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>同じ時間での精度と同じ反復での速度</title><style>
label[hidden]{display:none}
body{font:15px/1.55 system-ui;color:#213949;max-width:1080px;padding:16px;margin:auto}h1{font-size:1.45rem}h2{font-size:1.15rem}a{color:#1561a0}select{font:inherit;padding:3px}label{display:inline-block;margin:4px 18px 4px 0}section{border-top:1px solid #acbdc4;margin-top:18px;padding-top:4px}div{overflow:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{padding:6px 7px;text-align:right;border-bottom:1px solid #d3e0e4}th{background:#eef5f7}th:first-child,td:first-child{text-align:left}.better{color:#086955}.worse{color:#a13320}summary{cursor:pointer}p{margin:10px 0}small{color:#516474}
</style><a href="./">進捗とLarge</a>　<a href="study69.html">異なるルールでの検証</a><h1>同じ学習時間でどこまで進むか</h1>
<p>3人精算の係数を保存し、自分の手ごとに1回展開。両方式で同じ2行積和を使用。下の反復数は第二passの時間枠に収まった最後の反復です。評価・起動・第一passは枠外。8人の本番解ではありません。</p>
<label>時間枠 <select id="length"><option value="short">短時間</option><option value="later">通常版の終点まで</option></select></label>
<label>学習 <select id="group"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>ボード組 <select id="draw"><option value="-1">両方</option><option value="0">1</option><option value="1">2</option></select></label>
<label>混合ハンド <select id="hands"><option value="same">同じ対照</option><option value="other">別学習の対照</option></select></label>
<label>固定時点 <select id="fixed"><option value="clock">時間枠の終わり（当初判定）</option><option value="common">同一反復の終点（別集計）</option></select></label>
<p>金額はbb。逸脱とHeldは1人あたり。固定は通常版で10～90%混合したRFI。符号はOpen−Fold、偏りは各席の符号平均を絶対値にしてから合算。採点用の継続戦略・ボードは学習とは別。Heldは標本を分けた推定で負になる場合があります。</p>
<details><summary>試験ごとの判定</summary><p>表示設定によらず、2学習と2組のボードを使用。逸脱とHeld、両固定集合の絶対差と偏りが平均で悪化せず、各学習で逸脱が低下すること。判定に失敗しても、同じ反復数の計算が速くなったかどうかは別に見ます。比較した全試行で同じ反復まで学習し、入力・両passのPF・HU・3人表・学習信号・2組の行動EVと評価値を過去の研究版と照合しました。</p></details>
<main></main><script>
const data=DATA, get=id=>document.getElementById(id).value,avg=a=>a.reduce((p,q)=>p+q)/a.length,fmt=x=>x.toFixed(5);
function response(d,z,group,draw,other){
const choose=x=>(group<0||x.learner===group)&&(draw<0||x.draw===d.bank.eval_seed+draw);
let h=`<details><summary>BBの対単独Openだけを前後で交換</summary><p><a href="defence-${d.code}.html" target="_blank" rel="noopener">交換した5通りのレンジ</a>　前＝通常版の終点、後＝再利用版の追加反復。BBの最初の判断だけを替え、3bet後やコールが入った局面は含めません。25%は後の解でこの応答だけ前を25%混ぜたもの。</p><div><table><tr><th>戦略</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>`;
const keys=['conv','held','absolute','signed','bias'];
for(const [k,title] of Object.entries({prior:'前',only:'BBだけ後',rest:'BBだけ前',all:'後',blend:'25%'})){
const r=z.paired[k].filter(choose);
h+=`<tr><td>${title}</td>`+keys.map((v,i)=>`<td>${fmt(avg(r.map(x=>(other&&i>=2?x.other:x)[v])))}</td>`).join('')+'</tr>'}
if(!other)for(const [n,title] of ['BBの寄与','それ以外の寄与'].entries()){
const rows=z.attribution.filter(choose);h+=`<tr><td>${title}</td>`+keys.map(v=>`<td>${fmt(avg(rows.map(x=>x[v][n])))}</td>`).join('')+'</tr>'}
return h+`</table></div><p>${other?'':'寄与は変更順を入れ替えた平均。足すと後−前。'}25%と後の全体比較：${z.fail.length?'未達（'+z.fail.join('・')+'）':'基準を満たす'}。変換時間は別枠です。</p></details>`}
function recovery(x,group,variant){
let h='<details><summary>Openのマイナスは後続の判断で回復するか</summary><p>固定した手での max(0, Fold−Open) の平均。Openの頻度は掛けません。自分のOpen後のPFだけを最適化し、同じボードで評価した場合と、別の組で評価した場合を比較。2組を交互に使います。</p><div><table><tr><th>戦略</th><th>元の不足</th><th>同じ組</th><th>別の組</th><th>別の組でプラス側へ</th></tr>';
for(const k of ['all',variant]){
const a=x.filter(r=>r.mode===k&&(group<0||r.learner===group));
h+=`<tr><td>${k==='all'?'通常':k==='expand'?'再利用':'中心平均'}</td><td>${fmt(avg(a.map(r=>r.negative)))}</td><td>${fmt(avg(a.map(r=>r.same.negative)))}</td><td>${fmt(avg(a.map(r=>r.cross.negative)))}</td><td>${(avg(a.map(r=>r.cross.flips))*100).toFixed(1)}%</td></tr>`}
return h+'</table></div><p>最終列は負から0以上へ移った分の、固定重み全体に対する割合。相手とPostflopは固定。採点価格で打ち方を選ぶ診断で、求解には使用しません。</p></details>'}
function follow(d,group,draw,other){
const u=d.follow,take=r=>(group<0||r.learner===group)&&(draw<0||r.draw===d.bank.eval_seed+draw);
let h=`<details><summary>初回の一様戦略だけを後続で置き換える</summary><p><a href="follow-${d.code}.html" target="_blank" rel="noopener">補正前後のレンジ</a>　各席の最初の判断を固定。自分の2度目以降の手番だけ、第一反復を第一passの応答で置換。変換は別枠。負のOpen損はマイナス部分に実際のOpen率を掛けた固定集合内の平均。</p><div><table><tr><th>更新</th><th>NashConv</th><th>Held</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th>${other?'':'<th>負のOpen損</th>'}</tr>`;
for(const [mode,label] of [['all','通常'],['centered','中心']])for(const [src,key] of [[d,'before'],[u,'after']]){
const a=src.paired[mode].filter(take);
h+=`<tr><td>${label}${src===u?'＋補正':''}</td>`+['conv','held','absolute','signed','bias'].map((k,i)=>`<td>${avg(a.map(r=>(other&&i>=2?r.other:r)[k])).toFixed(6)}</td>`).join('')+(other?'':`<td>${avg(u.local.filter(r=>take(r)&&r.mode===mode).map(r=>r[key].open_loss)).toFixed(6)}</td>`)+`</tr>`}
h+='</table></div><p>'+d.training.map((r,i)=>{const a=r.runs.centered.seconds,b=u.changes[2*i+1].seconds;return `${r.seed}：中心平均 ${a.toFixed(3)}秒 ＋ 補正 ${b.toFixed(3)}秒 ＝ ${(a+b).toFixed(3)}秒（${a+b<=r.budget?'枠内':'枠外'}）`}).join('　')+'</p>';
if(d.holdout){const t=d.holdout;h+=`<p>追加検査・高密度の継続先、別ボード、全学習。通常→中心＋補正：`+['all','combined'].map(k=>`逸脱 ${fmt(t.summary[k].conv)}、固定絶対差 ${fmt(t.summary[k].absolute)}、偏り ${fmt(t.summary[k].bias)}`).join(' → ')+`。${t.fail.length?'未達（'+t.fail.join('・')+'）':'精度基準を満たす'}。補正時間は別。</p>`}
return h+'</details>'}
function render(){const group=+get('group'),draw=+get('draw'),other=get('hands')==='other',later=get('length')==='later',center=get('length')==='centered';let page='';
document.getElementById('fixed').parentElement.hidden=later||center;
if(center)page+='<p>両方で精算を再利用。第二passの2回目から、次のPF戦略だけを変えます。今回の利得差を0.5倍と1.5倍にした2つの仮戦略の平均と通常版を比較。固定した手は以前の通常版終点（4人56回・3人80回）。学習時間を揃え、新しい評価ボードで採点。</p>';
if(later)page+='<p>通常版が規定回数に達した秒数を学習ごとに再利用版の上限とし、通常版の終点で手を固定。早期の混合が欠けた100bbと席別偏りが悪化した4人で追試。元の試験の判定は変更しません。</p>';
for(const source of data){if((later&&!source.late)||(center&&!source.centered))continue;
const d=center?source.centered:source,g=source.game,variant=center?'centered':'expand';let ref;
const choose=(r,i)=>group<0||group===i,active=d.training.filter(choose),panel=center?d:later?d.late:d[get('fixed')],extra=later?panel.training.filter(choose):[],common=!center&&!later&&get('fixed')==='common';
const cap=later?extra.map(x=>x.budget.toFixed(2)).join(' / '):active[0].budget;
page+=`<section><h2>${d.code}　${g.seats}人・${g.stack}bb・${g.ante?'1/1/1':'0.5/1'} ｜ ${cap}秒${source.dense?'・高密度の継続先':''}</h2><p><a href="${center?'centered':later?'later':'timed'}-${d.code}.html" target="_blank" rel="noopener">両学習のレンジと差分</a>　学習seed ${active.map(x=>x.seed).join(' / ')}　継続先 ${d.bank.seed}　評価 ${d.bank.eval_boards}ボードずつ</p>`;
if(!later&&!center&&d.missing.length)page+=`<p>時間枠の通常版で固定混合なし：${d.missing.map(x=>`学習${x.learner+1}の${['BTN','SB','BB','CO'][x.seat]}`).join('、')}。当初判定は不能。固定時点を切り替えると別集計を確認できます。</p>`;
if(common)page+=`<p>別集計：同じ${active[0].steps}回の終点で混合した手を固定し、時間枠内の両方策を比較。終点の戦略を採点したものではありません。</p>`;
page+='<div><table><tr><th>計算</th><th>反復（学習順）</th><th>NashConv</th><th>Held</th><th>最大席</th><th>固定絶対差</th><th>符号</th><th>席別偏り</th></tr>';
for(const mode of ['all',variant]){const r=(panel||d.common).paired[mode].filter(x=>(group<0||x.learner===group)&&(draw<0||x.draw===d.bank.eval_seed+draw));
const v=['conv','held','worst','absolute','signed','bias'].map((k,i)=>avg(r.map(x=>(other&&i>=3?x.other:x)[k])));if(mode==='all')ref=v;
const steps=later?extra.map(x=>mode==='all'?x.old_steps:x.clock.step):active.map(a=>a.runs[mode].step);
page+=`<tr><td>${mode==='all'?'通常':center?'中心平均':'再利用'}</td><td>${steps.join(' / ')}</td>`+v.map((x,i)=>{if(!panel&&i>=3)return '<td>—</td>';const delta=i===4?Math.abs(x)-Math.abs(ref[i]):x-ref[i];return `<td class="${delta<0?'better':delta>0?'worse':''}">${fmt(x)}</td>`}).join('')+'</tr>'}
page+='</table></div>';if(panel)page+=`<p>${common?'別集計：':''}全学習・全ボード組・両混合集合での判定：${panel.fail.length?'未達（'+panel.fail.join('・')+'）':'基準を満たす'}</p>`;
if(panel?.recovery&&!other&&draw<0)page+=recovery(panel.recovery,group,variant);
if(center&&d.follow)page+=follow(d,group,draw,other);
if(later){
page+='<small>'+extra.map(x=>`${x.seed}：再利用版 ${x.clock.seconds.toFixed(3)}秒 ≤ 上限 ${x.budget.toFixed(3)}秒 ＜ 次の完了 ${x.clock.next_seconds.toFixed(3)}秒`).join('　')+'</small>';
if(panel.split&&!other){
const split=panel.split.filter(x=>(group<0||x.learner===group)&&(draw<0||x.draw===d.bank.eval_seed+draw));
const fields=['retained','stayed','exited','old_loss','policy','quote','loss'],stat=(k,s)=>avg(split.map(x=>(s===null?x.values:x.seat[s])[k]));
page+='<details><summary>固定した手はまだ混合か、ミスによる損はどう変わったか</summary><p>残存は通常版での重みのうち再利用版でも10〜90%の割合。残った手と外れた手の寄与を足すと固定絶対差の増減。局所損はその手で最善の行動と比べた損で、下流の打ち直しはしません。確率と価格を替える順序を入れ替えて平均。</p><div><table><tr><th>席</th><th>残存</th><th>残った手の寄与</th><th>外れた手の寄与</th><th>旧局所損</th><th>確率要因</th><th>価格要因</th><th>新局所損</th></tr>';
for(const s of [null,...Object.keys(split[0].seat)])page+=`<tr><td>${s===null?'合計':['BTN','SB','BB','CO'][s]}</td>`+fields.map(k=>`<td>${k==='retained'?(100*stat(k,s)).toFixed(1)+'%':fmt(stat(k,s))}</td>`).join('')+'</tr>';
page+=`</table></div><p>逆に再利用版で混合した手だけで両方を比較：絶対差 ${fmt(stat('new_on_old_absolute',null))} → ${fmt(stat('new_on_new_absolute',null))}、席別偏り ${fmt(stat('new_on_old_bias',null))} → ${fmt(stat('new_on_new_bias',null))}。元の判定は変えません。</p></details>`}
if(panel.response)page+=response(d,panel.response,group,draw,other);
page+='</section>';continue}
page+=`<details><summary>同じ${active[0].steps}回まで進めた実測秒数と、時間枠の境界</summary><div><table><tr><th>seed・計算</th><th>最終枠内</th><th>次の反復</th><th>第一pass</th><th>第二pass</th><th>評価・起動込み</th></tr>`;
for(const t of active)for(const key of ['all',variant]){const a=t.runs[key];page+=`<tr><td>${t.seed}・${key==='all'?'通常':center?'中心平均':'再利用'}</td>`+['seconds','next_seconds','prefix','final','wall'].map(k=>`<td>${a[k].toFixed(3)}</td>`).join('')+'</tr>'}
page+='</table></div></details></section>'}
document.querySelector('main').innerHTML=page}
const lengthSelect=document.getElementById('length');
if(data.some(d=>d.centered))lengthSelect.add(new Option('更新則の比較','centered'));
lengthSelect.parentElement.hidden=!data.some(d=>d.late||d.centered);
if(Array.from(lengthSelect.options).some(o=>o.value===location.hash.slice(1)))lengthSelect.value=location.hash.slice(1);
document.addEventListener('change',render);render();</script></html>'''


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(HTML.replace('DATA',json.dumps(collect(a.root),allow_nan=False,separators=(',',':'))),encoding='utf-8')
