"""Publish a cash solver run with all 169 action values, without re-evaluating it."""
import argparse
import base64
import html
import json
import math
from pathlib import Path
import struct
import subprocess

from view import Rows, render_page, viewer


SCRIPT = r'''
{
const main=document.getElementById('main');
let selected=0;
const summary=document.createElement('div');
const panel=document.createElement('div');
panel.style.cssText='min-width:290px;max-width:400px;line-height:1.5';
function detail(){
 const n=D.nodes[cur],c=selected,h=D.quality;
 const raw=decode(n.values);
 const buf=new DataView(raw.buffer,raw.byteOffset,raw.byteLength),offset=c*n.acts.length*8;
 const p=n.acts.map((_,a)=>buf.getFloat32(offset+a*8,true));
 const ev=n.acts.map((_,a)=>buf.getFloat32(offset+a*8+4,true));
 const best=Math.max(...ev),known=Number.isFinite(best);
 const title=`${n.actor}　${cname(c)}　／　Pot ${bb(n.pot)}bb`;
 summary.innerHTML=`<b>${L[0]}</b>　分類用 ${h.first.toLocaleString()} ＋ 最終 ${(h.iterations-h.first).toLocaleString()} 反復　／　評価 ${h.boards.toLocaleString()} ボード<br>PF逸脱利得 ${h.conv.toFixed(5)} bb/人　／　Held ${h.held.toFixed(5)} bb/人　／　最大 ${h.worstSeat} ${h.worst.toFixed(5)} bb`;
 summary.style.cssText='background:#eff5f6;padding:10px;border-left:4px solid #227e77;line-height:1.65';
 let s=`<h3 id="handName">${title}</h3><p>左のハンドを選ぶと、そのハンドの各選択肢を比較できます。</p>`;
 s+='<table id="valueTable" class="f"><tr><th>行動</th><th>頻度</th><th>EV (bb)</th><th>最高との差</th></tr>';
 n.acts.forEach((a,k)=>{
  const good=known&&ev[k]===best;
  s+=`<tr${good?' style="background:#e1f2ed"':''}><td>${aname(a)}</td><td>${(p[k]*100).toFixed(2)}%</td><td>${known?ev[k].toFixed(4):'—'}</td><td>${known?(ev[k]-best).toFixed(4):'—'}</td></tr>`;
 });
 s+='</table>';
 if(known){
  const mean=ev.reduce((t,x,k)=>t+x*p[k],0)/p.reduce((t,v)=>t+v,0);
  s+=`<p>混合時のEV ${mean.toFixed(4)} bb</p>`;
 }else{s+='<p>このハンドの行動別EVは記録されていません。</p>'}
 if(!n.p[L[0]].r[c])s+='<p>この席の到達率が表示精度で0です。実戦用の頻度と解釈しないでください。</p>';
 s+='<p class="note">EVはハンド開始からの増減。ここで1回だけ行動を選び、以後は全席が保存された平均戦略を使う場合の推定値です。緑は推定EV最大。僅差の順位は標本や反復によって変わり得ます。最適な純粋戦略を示すものではありません。</p>';
 panel.innerHTML=s;
 for(const td of main.querySelectorAll('td[data-c]')){
  td.style.outline=+td.dataset.c===c?'2px solid #171717':'';
  td.style.outlineOffset='-2px';td.style.cursor='pointer';
 }
}
function attach(){
 main.prepend(summary);
 main.querySelector('.grids').append(panel);
 detail();
}
main.addEventListener('click',e=>{
 const td=e.target.closest('td[data-c]');if(!td)return;
 selected=+td.dataset.c;detail();tip.style.display='none';
});
const original=render;
render=function(){original();attach()};
attach();
}
'''


def unpack(stream, report):
    h=json.loads(next(stream))
    if (h['hash'],h['iterations'],h['first'])!=(report['configHash'],report['iterations'],report['pass1Iterations']):
        raise ValueError('solution and run report do not match')
    if report['utilityUnit']!='BB':
        raise ValueError('requires cash BB values')
    scores=report['evaluation']
    seats=sorted(scores['seats'],key=lambda s:s['seat'])
    worst=max(seats,key=lambda s:s['gain'])
    h.update(conv=scores['nash_conv']/len(seats),held=scores['held_nash_conv']/len(seats),
             worst=worst['gain'],worstSeat=worst['position'])
    profiles={}
    extras={}
    for line in stream:
        path,actor,actions,pot,probs,ev=json.loads(line)
        path=tuple(path)
        if path in profiles or len(probs)!=169 or len(ev)!=169:
            raise ValueError('duplicate or incomplete strategy block')
        payload=bytearray()
        pack=struct.Struct('<'+'ff'*len(actions)).pack
        for p,values in zip(probs,ev,strict=True):
            if abs(sum(p)-1)>0.0001:
                raise ValueError('non-normalized strategy row')
            numbers=values or [math.nan]*len(p)
            payload.extend(pack(*(v for pair in zip(p,numbers,strict=True)for v in pair)))
        profiles[path]=dict(actor=actor,actions=actions,probabilities=Rows(probs,len(actions)))
        extras[path]=dict(pot=pot,values=base64.b64encode(payload).decode('ascii'))
    if len(profiles)!=h['count']:
        raise ValueError('missing decisions')
    return profiles,extras,h,[s['position']for s in seats]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('reader',type=Path)
    p.add_argument('run',type=Path)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--name',required=True)
    args=p.parse_args()
    report=json.loads((args.run/'run.json').read_bytes())
    with subprocess.Popen([args.reader,args.run/'solution.mwsol'],stdout=subprocess.PIPE)as proc:
        profiles,extras,h,seats=unpack(proc.stdout,report)
        if proc.wait():
            raise ValueError('solution read failed')
    name=html.escape(args.name)
    def decisions():
        for node in viewer.build([(name,profiles)],seats,{},{},{}):
            node.update(extras.pop(tuple(node['path'])))
            yield node
    render_page(args.out,dict(labels=[name],ref=None,bb=h['bb'],nodes=decisions(),quality=h),extra_script=SCRIPT)


if __name__=='__main__':
    main()
