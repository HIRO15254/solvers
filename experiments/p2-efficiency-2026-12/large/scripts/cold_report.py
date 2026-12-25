"""Produce a standalone comparison from saved 8-max decisions and dry-run estimates."""
import json
from seat_capacity import STUDY, RECORDS, GIB
from id_persistence import load, write


NAMES = {'CO':'CO・BTNのみ', 'HJ':'HJ・CO・BTN', 'HJ_noCOover':'HJ以降、COのOvercallなし',
         'HJ_noIPover':'HJ以降、IPのOvercallなし', 'any_noIPover':'全席、IPのOvercallなし', 'BTN':'BTNのみ'}
EXCEPTIONS = {'overBTN':'全席、OvercallはBTNのみ', 'overCO':'全席、OvercallはCOのみ',
              'overLate':'全席、OvercallはCO・BTN', 'overEarly':'全席、OvercallはLJ・HJ'}


def local_risk(data, estimates):
    # All probabilities in these full-precision snapshots are strictly positive.
    # Recover counterfactual deal mass before Call, including hands rarely called.
    profiles = data['profiles']
    shared = []
    scores = {}
    for key, other in [('public','standard'), ('standard','public')]:
        rows = []
        for i,(r,t) in enumerate(zip(profiles[key]['rows'],profiles[other]['rows'],strict=True)):
            assert r['path'] == t['path']
            assert min(r['probs']) > 0
            reach = [w/p for w,p in zip(r['by_class'], r['probs'], strict=True)]
            assert abs(sum(reach)-r['reach']) < 1e-12 and min(reach) >= 0
            benefit = [w*max(g,0) for w,g in zip(reach,r['gap'],strict=True)]
            assert abs(sum(v*p for v,p in zip(benefit,r['probs'],strict=True))-r['favorable']) < 1e-12
            both = sum(v for v,h in zip(benefit,t['gap'],strict=True) if h>0)
            if key=='public' and r['prior']:
                shared.extend([i,hand,g,h] for hand,g,h in zip(data['hands'],r['gap'],t['gap'],strict=True)
                              if g>0 and h>0)
            rows.append(dict(all=sum(benefit), both=both, called=r['called'], used=r['favorable']))
        scores[key] = rows
    groups = {}
    for cfg in estimates:
        if cfg['seats']!=8 or cfg['threads']!=16:
            continue
        name = cfg['first']
        blocked = [x.replace('UTG1','UTG+1') for x in cfg['blocked']]
        ids = [i for i,r in enumerate(profiles['public']['rows']) if
               (not r['prior'] and r['actor'] in blocked) or
               (r['prior'] and r['prior'] not in blocked and r['actor'] in cfg['over'])]
        groups[name] = {}
        for key,rows in scores.items():
            totals = {field:sum(rows[i][field] for i in ids) for field in rows[0]}
            if name in profiles[key]['groups']:
                assert abs(totals['called']-profiles[key]['groups'][name]['called']) < 1e-12
            assert 0 <= totals['both'] <= totals['all'] and totals['used'] <= totals['all']
            groups[name][key] = totals
    return dict(groups=groups, shared=shared, scores=scores)


def build():
    data = load(RECORDS/'cold-call.json')
    estimates = load(RECORDS/'cold-capacity.json')['rows']
    old = load(RECORDS/'seat-capacity.json')['rows']
    memory = []
    for n in (8,7):
        before = [x for x in old if x['seats']==n and x['training_boards']==32 and x['hu_menu']=='full']
        memory.append([n,'現行ルール', before[0]['resources']['nodes'],
                       *[next((r['resources']['memoryEstimateBytes']/GIB for r in before if r['threads']==t), None)
                         for t in (16,20,24,32)]])
        for k,label in (NAMES | EXCEPTIONS).items():
            rows = [r for r in estimates if r['first']==k and r['seats']==n]
            if rows:
                assert [r['threads'] for r in rows] == [16,20,24,32] and len({r['nodes'] for r in rows})==1
                memory.append([n,label,rows[0]['nodes'], *[r['bytes']/GIB for r in rows]])
    a,b = data['profiles'].values()
    assert len(a['rows']) == len(b['rows']) == 35
    for profile in (a,b):
        for group in NAMES:
            first = {'CO':4,'HJ':3,'HJ_noCOover':3,'HJ_noIPover':3,'any_noIPover':1,'BTN':5}[group]
            blocked = sum(r['called'] for r in profile['rows'] if r['prior'] is None and len(r['path']) < first)
            if 'over' in group:
                blocked += sum(r['called'] for r in profile['rows'] if r['prior'] and
                               (group=='any_noIPover' or r['prior'] in ('CO','HJ')) and
                               (group!='HJ_noCOover' or r['actor']=='CO'))
            assert abs(blocked - profile['groups'][group]['called']) < 1e-12
    for x,y in zip(a['rows'],b['rows'],strict=True):
        assert x['path']==y['path'] and x['raise_to']==y['raise_to']
        for row in [x,y]:
            assert abs(sum(row['by_class']) - row['called']) < 1e-12
            assert abs(row['reach']*row['frequency'] - row['called']) < 1e-12
    risk = local_risk(data, estimates)
    assert risk['groups'].keys() == (NAMES | EXCEPTIONS).keys()
    write(RECORDS/'cold-risk.json', risk)
    data.update(memory=memory,names=NAMES | EXCEPTIONS, risk=risk, cost=load(RECORDS/'spot-break-even.json'))
    return PAGE.replace('/*DATA*/',json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')))


PAGE = '''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>8人Large｜IPコールドコールをどこまで残すか</title>
<style>
body{background:#101923;color:#e1e9f3;font:15px/1.7 system-ui,sans-serif;margin:1.3rem auto;max-width:960px;padding:0 12px 3rem}a{color:#8ddaff;margin-right:1em}h1{font-size:1.5rem}h2{font-size:1.14rem;margin:1.5em 0 .4em}th,.note,small{color:#afc1d4}strong,.fit{color:#70e8c4}select{font:inherit;color:inherit;background:#192e43;border:1px solid #55718b;padding:.3em;border-radius:4px;max-width:100%}p{margin:.6em 0}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td,th{border-bottom:1px solid #364758;text-align:right;white-space:nowrap;padding:.36em .5em}td:first-child,th:first-child{text-align:left}.scroll{overflow:auto}#hands{max-height:390px;margin-top:8px}#hands th{position:sticky;top:0;background:#192e43}#memory td:nth-child(2){text-align:left}#money td:nth-child(2),#money td:nth-child(3){background:#19313c}small{display:block;margin-top:.5em}nav{display:flex;flex-wrap:wrap}summary{cursor:pointer}
</style><nav><a href="index.html">進捗</a><a href="seat-similarity.html">人数削減との比較</a><a href="solution-large.html">公開版の全判断</a><a href="solution-std1000.html">標準版の全判断</a></nav>
<h1>8席を残して、IPのコールドコールを絞る</h1>
<p><strong>CO・BTN限定なら8人・32スレッドでも64 GiB機の目安以内。</strong> HJも残す場合はスレッド数との兼ね合いがあります。どちらも3点Openに対する非ブラインドの初回Callだけを対象とし、SB・BB、3bet、OpenerのCallは制限しません。</p>
<p class="note">8人Largeの1,000回時点の2解を参照。元の木と戦略は変更せず、別入力でメモリだけを見積もりました。制限した木の求解結果ではありません。</p>
<h2>最初に制限されるCallは何回あるか</h2><div id="money" class="scroll"></div>
<small>左の2列は全配札1万回に対する回数。最初に禁止されるCallだけを数え、その後の判断は二重に数えません。右の2列はそのCallがFold・Raiseの両方より有利な部分の合計（bb/100配札）。保存された行動EVを使い、マイナスの手とは相殺していません。再均衡後の損失やその上限ではありません。</small>
<h2>低頻度でもCallが有利な手を失うか</h2>
<p>保存解が実際にCallしたかを問わず、手ごとに一番高い行動EVを選ぶとき、Callを外すといくら失うか。全配札の到達量で加重した値です。右の2列では、<strong>もう一方の解でもCallが最も有利</strong>な手だけを集計します。</p>
<div id="risk" class="scroll"></div>
<small>単位はbb/100配札。例えばUTGが開きUTG+1のCallを禁止した場合、そこから先のOvercallは加算しません。すべて制限前の相手・後続・価格を固定した局所比較であり、制限後のNashConvや損益を予測するものではありません。2解間で評価設定や戦略も違うので、一致しないことは誤差の証明ではありません。</small>
<details><summary>両方でCallが有利だったIPのOvercall</summary><div id="shared" class="scroll"></div><small>EV差はCall − max(Fold, Raise)、単位はbb。各局面に到達してこの手を持ったときの値です。</small></details>
<h2>Openに対して全員Foldで回ってきた場合</h2><div id="direct" class="scroll"></div>
<p class="note">各判断に到達したときのCall率。Openした手や先行Foldのカード除去を含みます。加速版と標準版が異なる局面は、片方の低頻度だけで「不要」とは判定できません。</p>
<h2>メモリ見積もり（GiB）</h2><div id="memory" class="scroll"></div>
<small>緑は64 GiBの80%（51.2 GiB）以内。数字の列は学習スレッド数。「—」は未測定。学習32ボード、Postflopは元の設定。Overcallは3点に対して既に1人がCallした後のCall。7人は先頭を1席省いた別ゲーム。実際の最大メモリ・速度・費用は未測定です。</small>
<h2 id="cost">64 GiBにすると安くなる条件</h2>
<p id="basis"></p><div id="limits" class="scroll"></div>
<small id="prices"></small>
<p>既存の分類結果は元の8人用です。木を変える案では分類をやり直し、その時間も含めて上表の時間内に終わる必要があります。メモリやノードの比率は速度比ではありません。特に24スレッドのOvercall制限案はOSから見えるRAMが62.72 GiB未満だと80%の目安に届きません。</p>
<h2>ハンド別：Callと次善手のEV差</h2><label>判断 <select id="pick"></select></label><p id="detail"></p><div id="hands" class="scroll"></div>
<small>差はCall − max(Fold, Raise)、単位はbb。Callが有利なら正。両解のCall発生量の合計が多い順。各解固有の評価価格であり、同一戦略に対する独立な2回の採点ではありません。</small>
<details><summary>計算方法</summary><p>UTG+1、LJ、HJまでは同スート置換をまとめて重複のない配札を厳密積分。CO・BTNは先行Call（なければOpen）と本人を厳密積分し、残りを16組×2,048の共通配札で推定。上表の±は標準誤差1個分です。学習やEVの不確かさは含みません。後続の戦略変化、スクイーズの増減、再最適化を考慮するには別途検証が必要です。</p></details>
<script>
const d=/*DATA*/, el=id=>document.getElementById(id), p=x=>(100*x).toFixed(2)+'%', a=d.profiles.public,b=d.profiles.standard;
function table(id,head,rows){el(id).innerHTML='<table><thead><tr>'+head.map(x=>`<th>${x}</th>`).join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>`<td>${x}</td>`).join('')+'</tr>').join('')+'</tbody></table>'}
const count=r=>(r.called*10000).toFixed(2)+(r.se?' ± '+(r.se*10000).toFixed(2):'');
table('money',['IPのCall許可','公開 / 1万','標準 / 1万','公開 有利分','標準 有利分'],Object.keys(a.groups).map(k=>[d.names[k],...[a,b].map(q=>count(q.groups[k])),...[a,b].map(q=>(q.groups[k].favorable*100).toFixed(4))]));
const label=r=>r.opener+' Open → '+(r.prior?r.prior+' Call → ':'')+r.actor;
table('risk',['IPのCall許可','公開','標準','両方で有利：公開','同：標準'],Object.entries(d.risk.groups).map(([k,t])=>[d.names[k],...[t.public.all,t.standard.all,t.public.both,t.standard.both].map(x=>(x*100).toFixed(5))]));
table('shared',['局面','手','公開 EV差','標準 EV差'],d.risk.shared.map(([i,h,x,y])=>[label(a.rows[i]),h,x.toFixed(3),y.toFixed(3)]));
table('direct',['判断','公開 Call率','標準 Call率','公開 / 1万','標準 / 1万'],a.rows.flatMap((r,i)=>r.prior?[]:[[label(r),p(r.frequency),p(b.rows[i].frequency),count(r),count(b.rows[i])]]));
table('memory',['人数','IPのCall許可','PFノード','16','20','24','32'],d.memory.map(([n,k,c,...t])=>[n,k,c.toLocaleString(),...t.map(x=>x===null?'—':`<span class="${x<=51.2?'fit':''}">${x.toFixed(2)}</span>`)]));
const c=d.cost;
el('basis').textContent=`元の木で分類済みの結果を使い、最終1,500回を計算する見積もりは${c.warm_hours.toFixed(2)}時間・$${c.reference_cost.toFixed(2)}。同額になる総課金時間を比較します。元の木で分類1,000回とその最終評価にかかった実測は${c.first_hours.toFixed(2)}時間。短縮案の所要時間は未測定です。`;
table('limits',['IPのCall許可','GiB','スレッド','AZ','Spot $/h','同額まで','高値なら'],c.cases.map(q=>[d.names[q.rule]||'現行ルール',q.ram,q.threads,q.rate.zone,q.rate.spot.toFixed(4),q.equal.toFixed(2)+' h',q.equal_high.toFixed(2)+' h']));
el('prices').textContent=`EC2 Linux/UNIX Spot、${c.end.slice(0,10)} ${c.end.slice(11,16)} UTCまでの72時間。c6i各サイズの時点最安AZと、そのAZでの期間最高単価を使用。ディスク・IP $${c.disk_ip}/h、転送 $${c.transfer}を仮定。既使用概算 $${c.spent.toFixed(2)}、留保 $${c.reserve.toFixed(2)}、残り $${c.remaining.toFixed(2)}。中断・再試行を含まない試算で、起動や課金の承認ではありません。`;
el('pick').innerHTML=a.rows.map((r,i)=>`<option value="${i}">${label(r)}</option>`).join('');
function show(){const j=+el('pick').value,r=a.rows[j],s=b.rows[j];el('detail').textContent=`Call率：公開 ${p(r.frequency)} ／ 標準 ${p(s.frequency)}　比較するRaise先：${r.raise_to.split(':')[1]}点`;
const ids=d.hands.map((h,i)=>i),w=i=>r.by_class[i]+s.by_class[i];ids.sort((i,j)=>w(j)-w(i));table('hands',['手','公開 Call','標準 Call','公開 EV差','標準 EV差'],ids.map(i=>[d.hands[i],p(r.probs[i]),p(s.probs[i]),r.gap[i].toFixed(3),s.gap[i].toFixed(3)]))}
el('pick').value=a.rows.findIndex(r=>r.actor==='HJ'&&!r.prior);el('pick').onchange=show;show();</script></html>'''


if __name__ == '__main__':
    (STUDY/'public/cold-call.html').write_text(build(), encoding='utf8')
