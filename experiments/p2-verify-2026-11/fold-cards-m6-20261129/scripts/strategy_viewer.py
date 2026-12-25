"""Write a self-contained HTML page that walks a Preflop tree and shows class profiles side by side.

usage: python strategy_viewer.py --seats BTN,SB,BB,UTG,HJ,CO --out PAGE.html [--reference REF.json ...]
           [--reference-label NAME] [--values LABEL=NODE_EV.json[.gz]]... [--menu-sources NODES.json]
           [--bb-chips 1000]
           LABEL=PROFILE.json [LABEL=PROFILE.json ...]

Every profile (p2-class-profile) must come from the same tree; --seats names its seats in the profiles' order.
The page walks the tree by action and draws every node's 13x13 grid (pairs on the diagonal, suited above it) as
stacked action bars, one grid per profile, dimmed by the actor's own reach under that profile. A second view
draws the difference of two sources in one quantity (raise with the all-in, the all-in, call or check, fold).
Line probabilities multiply every seat's combo-weighted reach and ignore card removal, so they are approximate.

With --reference (the file that reference_distance.py reads), the reference nodes are found by replaying their
histories through the tree as reference_distance.py does, and a node that is one of them also shows the
reference's grid in four kinds (fold, call or check, raise of any size, all-in raise), the frequencies of every
source on the reference's range, and the distance that reference_distance.py prints (total variation per class
after merging raise and all-in). When two reference histories replay to one node, the likelier one is shown.
Such a node also lists the reference's own actions with their frequencies and the classes that add most to the
distance, and the tooltip of a class shows the reference's own actions with its EVs (its unit, against fold)
and, with --values (the output of the example `node_ev_cards` for the profile of that LABEL), our action values
(the payout unit, against fold). The two units differ, so compare signs and order, not sizes. The side list of
the reference's nodes sorts by line probability, by distance or by the product, and filters by seat and by the
kind of decision; a third view sums the distance by kind and by seat, lists every seat's first-in frequency and
the nodes that add most to the total, and each row opens its node. A checkbox measures every distance of the page
with the all-in apart from the other raises (four kinds) instead. Without a reference the difference view
starts as the last profile minus the first; with one, as the first profile minus the reference.
With --menu-sources (the nodes.json that ../../w-wizard-icm-20261119/scripts/w_tree.py writes for a tree built
from a reference's menus), every node says whether its menu is the reference's or was inferred and by which
rule, and the third view counts the nodes of every source and the probability of entering the inferred ones.
The page layout follows ../../../p2-method-2026-10/gtow-fixed/viewer.py, which needs the reference's EVs and
equal menus.

Python standard library only. A page built with --reference holds the reference's values: keep it local-only.
"""
import argparse
import html
import json
from math import fsum
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference_distance as rd  # noqa: E402

wc = rd.wc
COMBOS = [6 if r == c else 4 if r < c else 12 for r in range(13) for c in range(13)]
REFERENCE_KINDS = ["fold", "call", "raise", "all-in"]


def reaches(nodes, seats):
    """Per path: every seat's own reach per class, following the profile."""
    out = {(): [[1.0] * 169 for _ in range(seats)]}
    for path in sorted(nodes, key=len):
        node = nodes[path]
        for a, action in enumerate(node["actions"]):
            child = path + (action,)
            if child not in nodes:
                continue
            reach = list(out[path])
            reach[node["actor"]] = [x * row[a] for x, row in zip(reach[node["actor"]], node["probabilities"])]
            out[child] = reach
    return out


def permille(values):
    return [round(1000 * v) for v in values]


def reference_action(action):
    """How the page names one action of the reference."""
    code = action["code"]
    if code == "F":
        return "Fold"
    if code == "X":
        return "Check"
    if code == "C":
        return "Call（all-in）" if action["all_in"] else "Call"
    return ("All-in " if action["all_in"] else "Raise ") + f"{action['size_bb']:g}bb"


def reference_nodes(records):
    """Per path of our tree: the reference node replayed to it, in our class order: the four kinds, and the
    reference's own actions with their EVs where it has them."""
    out = {}
    for r in sorted(records, key=lambda r: r["lp"]):  # the likelier node keeps a shared path
        actions = r["node"]["actions"]
        codes = [rd.kind_of_code(a["code"]) for a in actions]
        kinds = [REFERENCE_KINDS.index("all-in" if a["all_in"] and code == "raise" else code)
                 for a, code in zip(actions, codes)]
        priced = any(a.get("ev") and any(e is not None for e in a["ev"]) for a in actions)
        ranges, strategy = [0] * 169, [[0.0] * len(REFERENCE_KINDS) for _ in range(169)]
        exact, values = [[0] * len(actions) for _ in range(169)], [None] * 169
        for k, ours in enumerate(r["index"]):
            ranges[ours] = round(1000 * r["node"]["range"][k])
            exact[ours] = permille(a["strategy"][k] for a in actions)
            for action, kind in zip(actions, kinds):
                strategy[ours][kind] += action["strategy"][k]
            if priced:
                values[ours] = [None if not a.get("ev") or a["ev"][k] is None else float(f"{a['ev'][k]:.4g}")
                                for a in actions]
        out[tuple(r["entry"]["path"])] = {
            "history": "-".join(r["history"]) or "root", "lp": r["lp"], "same": r["same_menu"], "group": r["group"],
            "range": ranges, "s": [permille(row) for row in strategy],
            "acts": [reference_action(a) for a in actions], "x": exact, "e": values if priced else None,
        }
    return out


def load_values(path):
    """A node_ev_cards dump (plain or .gz), by path. Its classes are in the grid's order."""
    import gzip
    with (gzip.open if str(path).endswith(".gz") else open)(path, "rt", encoding="utf-8") as handle:
        dump = json.load(handle)
    if dump["classes"][:14] != ["AA", "AKs", "AQs", "AJs", "ATs", "A9s", "A8s", "A7s", "A6s", "A5s", "A4s", "A3s",
                                "A2s", "AKo"]:
        raise SystemExit(f"{path}: unexpected class order")
    return {tuple(node["path"]): node for node in dump["nodes"]}


def build(profiles, seats, reference, values, sources):
    """The page data: one entry per tree node, with every profile's strategy and reach; at a reference node also
    every profile's action values where `values` has them; `sources` adds where the node's menu comes from."""
    first = profiles[0][1]
    for label, nodes in profiles[1:]:
        if set(nodes) != set(first) or any(nodes[p]["actions"] != first[p]["actions"] for p in first):
            raise SystemExit(f"{label}: tree differs from {profiles[0][0]}")
    paths = sorted(first, key=lambda p: (len(p), p))
    index = {p: i for i, p in enumerate(paths)}
    reach = {label: reaches(nodes, len(seats)) for label, nodes in profiles}
    for path in paths:
        node = first[path]
        per = {}
        for label, nodes in profiles:
            seat_reach = reach[label].pop(path)
            line = 1.0
            own = seat_reach[node["actor"]]
            weights = [w * x for w, x in zip(COMBOS, own, strict=True)]
            total = fsum(weights)
            for row in seat_reach:
                line *= (total if row is own else sum(w * x for w, x in zip(COMBOS, row))) / 1326
            # Aggregate before quantizing cells: two ranges with the same total
            # should not straddle a display rounding boundary after redistribution.
            probabilities = nodes[path]["probabilities"]
            frequencies = [
                fsum(w * p for w, p in zip(weights, column, strict=True)) / total
                for column in zip(*probabilities, strict=True)
            ] if total else [0.0] * len(node["actions"])
            per[label] = {
                "s": [permille(row) for row in probabilities],
                "r": permille(own),
                "freq": frequencies,
                "lp": float(f"{line:.3g}"),
            }
        item = {
            "path": list(path), "actor": seats[node["actor"]], "acts": node["actions"],
            "kids": {a: index[path + (a,)] for a in node["actions"] if path + (a,) in index}, "p": per,
        }
        if sources:
            item["m"] = sources[path]
        if path in reference:
            item["g"] = reference[path]
            own = {label: dump[path] for label, dump in values.items() if path in dump}
            own = {label: [[None if x is None else float(f"{x:.4g}") for x in row] for row in entry["ev"]]
                   for label, entry in own.items() if entry["actions"] == node["actions"]}
            if own:
                item["v"] = own
        yield item


PAGE = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><title>Preflop strategy viewer</title>
<style>
body{font:14px system-ui,sans-serif;margin:0;display:flex;height:100vh;color:#222;background:#fff}
#side{width:280px;overflow:auto;border-right:1px solid #ccc;padding:8px;box-sizing:border-box;font-size:12px}
#side div[data-go]{cursor:pointer;padding:2px 4px;border-radius:3px}#side div[data-go]:hover{background:#eef}
#side .cur{background:#dde}
#main{flex:1;overflow:auto;padding:12px}
h2{margin:8px 0 4px}h3{margin:14px 0 2px;font-size:14px}
tr[data-go]{cursor:pointer}tr[data-go]:hover{background:#eef}
.crumbs span{cursor:pointer;color:#036}.crumbs span:hover{text-decoration:underline}
.kids button{margin:2px;padding:4px 8px;border:1px solid #888;border-radius:4px;cursor:pointer;background:#fff}
.kids button:disabled{cursor:default;color:#999}
.ctl{margin:6px 0}.ctl label{margin-right:8px}.ctl select{margin-right:6px}
.grids{display:flex;gap:20px;flex-wrap:wrap;margin-top:10px}
.gt{font-weight:600;margin-bottom:2px}
table.g{border-collapse:collapse}table.g td{width:31px;height:26px;padding:0;border:1px solid #fff;position:relative;background:#f4f4f4}
td .bar{position:absolute;inset:0;display:flex}td .bar i{display:block;height:100%}
td b{position:absolute;left:2px;top:1px;font-size:10px;font-weight:600;color:#000;text-shadow:0 0 2px #fff}
td u{position:absolute;right:2px;bottom:0;font-size:10px;text-decoration:none;color:#000;text-shadow:0 0 2px #fff}
.legend span{display:inline-block;margin-right:10px}.legend i{display:inline-block;width:12px;height:12px;margin-right:3px;vertical-align:middle}
table.f{border-collapse:collapse;margin-top:6px}table.f td,table.f th{border:1px solid #ccc;padding:2px 6px;text-align:right}
table.f td:first-child,table.f th:first-child{text-align:left}
#tip{position:fixed;background:#fff;border:1px solid #888;padding:6px;font-size:12px;pointer-events:none;display:none;box-shadow:2px 2px 6px #0003}
.note{color:#666;font-size:12px}
</style></head><body>
<div id="side"></div><div id="main"></div><div id="tip"></div>
<script>
const D=__DATA__;
const L=D.labels,REF=D.ref;
let cur=0,mode="side",dim=true,split=false,q="raise",dx="p:"+L[REF?0:L.length-1],dy=REF?"ref":"p:"+L[0],sortKey="lp",fSeat="",fGroup="";
const GN={"open":"最初に入る","vs open":"openに対して","vs 3-bet+":"3-bet以降に対して","vs all-in":"all-inに対して","after a cold call":"cold callの後","after a limp":"limpの後"};
const MS={"captured":"外部の解と同じ（外部の解が示すnode）","menu":"外部の解と同じ（選択肢だけを取ったnode）","fold-call":"推定：solverの規則でraiseできないので、foldとcallだけ","over-all-in":"推定：all-inに面し、その上にall-inできる。まだ行動していない席はfoldとall-in、行動した席はfold・call・all-in","nearest":"推定：最も近い外部の解のnodeの選択肢の形を借りた"};
const shown=new Set(L);
const RANKS="AKQJT98765432";
const COMBOS=[...Array(169).keys()].map(i=>{const r=Math.floor(i/13),c=i%13;return r==c?6:r<c?4:12});
const KIND=["Fold","Call / Check","Raise","All-in"],KCOL=["#6d8db8","#5cb85c","#e8743b","#7a0019"];
const QN={raise:"raise（all-inを含む）",allin:"all-in",call:"call / check",fold:"fold"};
function cname(i){const r=Math.floor(i/13),c=i%13;if(r==c)return RANKS[r]+RANKS[r];return RANKS[Math.min(r,c)]+RANKS[Math.max(r,c)]+(r<c?"s":"o")}
function bb(x){return String(Math.round(x/D.bb*1000)/1000)}
function aname(a){const p=a.split(":");if(p[0]=="fold")return"Fold";if(p[0]=="check")return"Check";if(p[0]=="call")return"Call";
 if(p[0]=="raise-to")return(p[2]=="all-in"?"All-in ":"Raise ")+bb(+p[1])+"bb";return a}
function kind(a){if(a=="fold")return 0;if(a=="check"||a.startsWith("call"))return 1;return a.endsWith(":all-in")?3:2}
function color(a,acts){const k=kind(a);if(k!=2)return KCOL[k];const r=acts.filter(x=>kind(x)==2);
 const P=[["#e8743b"],["#f0a35e","#d9534f"],["#f5c27a","#e8743b","#c9302c"]][Math.min(r.length,3)-1];return P[Math.min(r.indexOf(a),P.length-1)]}
const IDX=new Map(D.nodes.map((n,i)=>[n.path.join("/"),i]));function find(p){return IDX.get(p.join("/"))}
function sname(key){return key=="ref"?REF:key.slice(2)}
function sources(n){const o=L.map(l=>"p:"+l);if(n.g)o.push("ref");return o}
function k4(n,key,c){if(key=="ref")return n.g.s[c].map(x=>x/1000);const s=n.p[key.slice(2)].s[c],o=[0,0,0,0];n.acts.forEach((a,k)=>o[kind(a)]+=s[k]/1000);return o}
function reach(n,key){return key=="ref"?n.g.range:n.p[key.slice(2)].r}
function qv(v){return q=="raise"?v[2]+v[3]:q=="allin"?v[3]:q=="call"?v[1]:v[0]}
function kfreq(n,key){const o=[0,0,0,0];let t=0;for(let c=0;c<169;c++){const w=COMBOS[c]*n.g.range[c];if(!w)continue;const v=k4(n,key,c);t+=w;for(let k=0;k<4;k++)o[k]+=w*v[k]}return o.map(x=>t?x/t:0)}
function tv(a,b){return(Math.abs(a[0]-b[0])+Math.abs(a[1]-b[1])+(split?Math.abs(a[2]-b[2])+Math.abs(a[3]-b[3]):Math.abs(a[2]+a[3]-b[2]-b[3])))/2}
function dist(n,key){let t=0,d=0;for(let c=0;c<169;c++){const w=COMBOS[c]*n.g.range[c];if(!w)continue;d+=w*tv(k4(n,key,c),k4(n,"ref",c));t+=w}return t?d/t:0}
function measure(){for(const n of D.nodes)if(n.g){n.g.d={};for(const l of L)n.g.d[l]=dist(n,"p:"+l)}}
measure();
function dnote(){return split?"fold、call、raise、all-inの4種類":"raiseとall-inをまとめた3種類"}
function pct(x){return(100*x).toFixed(1)+"%"}
function signed(x){return(x<0?"−":"+")+(100*Math.abs(x)).toFixed(1)}
function num(x){return x==null?"":(x<0?"−":"+")+Math.abs(x).toFixed(4)}
function refNodes(){return D.nodes.map((n,i)=>[n,i]).filter(([n])=>n.g)}
function wsum(S,l){const W=S.reduce((t,[n])=>t+n.g.lp,0);return W?S.reduce((t,[n])=>t+n.g.lp*n.g.d[l],0)/W:0}
function xfreq(n){const o=n.g.acts.map(()=>0);let t=0;for(let c=0;c<169;c++){const w=COMBOS[c]*n.g.range[c];t+=w;n.g.x[c].forEach((x,k)=>o[k]+=w*x/1000)}return o.map(x=>t?x/t:0)}
function worst(n,key){const out=[];let t=0;for(let c=0;c<169;c++){const w=COMBOS[c]*n.g.range[c];if(!w)continue;t+=w;out.push([c,w*tv(k4(n,key,c),k4(n,"ref",c))])}
 return out.sort((p,q)=>q[1]-p[1]).slice(0,12).filter(p=>p[1]>0).map(([c,v])=>[c,v/t])}
function modeCtl(){let h=`<div class="ctl">表示：<label><input type="radio" name="mode" value="side" ${mode=="side"?"checked":""}> 並べる</label><label><input type="radio" name="mode" value="diff" ${mode=="diff"?"checked":""}> 差を見る</label>`;
 if(REF)h+=`<label><input type="radio" name="mode" value="sum" ${mode=="sum"?"checked":""}> まとめ</label><label><input type="checkbox" id="split" ${split?"checked":""}> 距離でall-inをraiseと分ける</label>`;
 return h+`<label><input type="checkbox" id="dim" ${dim?"checked":""}> rangeで薄くする</label></div>`}
function summary(){const G=refNodes();let h=`<h2>${REF}との比較のまとめ</h2><div class="note">行を押すと、そのnodeへ移る。距離は、${dnote()}で測り、${REF}の到達確率で重みを付けた平均。</div>`;
 h+=`<h3>判断の種類ごとの距離</h3><table class="f"><tr><th>判断の種類</th><th>node</th><th>到達確率の和</th>`+L.map(l=>`<th>${l}</th>`).join("")+"</tr>";
 for(const k of Object.keys(GN).concat([""])){const S=G.filter(([n])=>!k||n.g.group==k);if(!S.length)continue;
  h+=`<tr><td>${k?GN[k]:"全部"}</td><td>${S.length}</td><td>${S.reduce((t,[n])=>t+n.g.lp,0).toFixed(3)}</td>`+L.map(l=>`<td>${wsum(S,l).toFixed(4)}</td>`).join("")+"</tr>"}
 h+=`</table><h3>席ごとの距離</h3><table class="f"><tr><th>席</th><th>node</th><th>到達確率の和</th>`+L.map(l=>`<th>${l}</th>`).join("")+"</tr>";
 for(const s of [...new Set(G.map(([n])=>n.actor))]){const S=G.filter(([n])=>n.actor==s);
  h+=`<tr><td>${s}</td><td>${S.length}</td><td>${S.reduce((t,[n])=>t+n.g.lp,0).toFixed(3)}</td>`+L.map(l=>`<td>${wsum(S,l).toFixed(4)}</td>`).join("")+"</tr>"}
 for(const [title,pickv] of [["最初に入る頻度（raiseとall-inの合計）",v=>v[2]+v[3]],["そのうちall-inの頻度",v=>v[3]]]){
  h+=`</table><h3>${title}</h3><table class="f"><tr><th>席</th>`+L.map(l=>`<th>${l}</th>`).join("")+`<th>${REF}</th>`+L.map(l=>`<th>${l} − ${REF}（点）</th>`).join("")+"</tr>";
  for(const [n,i] of G.filter(([n])=>n.g.group=="open").sort((a,b)=>a[0].path.length-b[0].path.length)){const rv=pickv(kfreq(n,"ref")),vs=L.map(l=>pickv(kfreq(n,"p:"+l)));
   h+=`<tr data-go="${i}"><td>${n.actor}</td>`+vs.map(v=>`<td>${pct(v)}</td>`).join("")+`<td>${pct(rv)}</td>`+vs.map(v=>`<td>${signed(v-rv)}</td>`).join("")+"</tr>"}}
 const W=G.reduce((t,[n])=>t+n.g.lp,0);
 h+=`</table><h3>全体の距離への寄与が大きいnode（${L[0]}）</h3><table class="f"><tr><th>node</th><th>判断の種類</th><th>到達確率</th>`+L.map(l=>`<th>${l}</th>`).join("")+`<th>寄与</th></tr>`;
 for(const [n,i] of G.slice().sort((a,b)=>b[0].g.lp*b[0].g.d[L[0]]-a[0].g.lp*a[0].g.d[L[0]]).slice(0,25))
  h+=`<tr data-go="${i}"><td>${n.actor}: ${n.g.history}</td><td>${GN[n.g.group]||n.g.group}</td><td>${n.g.lp.toFixed(4)}</td>`+L.map(l=>`<td>${n.g.d[l].toFixed(3)}</td>`).join("")+`<td>${(n.g.lp*n.g.d[L[0]]/W).toFixed(4)}</td></tr>`;
 h+="</table>";
 if(D.nodes[0].m){const known=n=>n.m[0]=="captured"||n.m[0]=="menu";
  h+=`<h3>行動の選択肢の出どころ（こちらの木の全node）</h3><table class="f"><tr><th>出どころ</th><th>node</th><th>外部の解と同じnodeから直接入る確率（${L[0]}、概算）</th></tr>`;
  for(const k of Object.keys(MS)){const S=D.nodes.filter(n=>n.m[0]==k);if(!S.length)continue;
   const enter=S.filter(n=>n.path.length&&known(D.nodes[find(n.path.slice(0,-1))])).reduce((t,n)=>t+n.p[L[0]].lp,0);
   h+=`<tr><td>${MS[k]}</td><td>${S.length}</td><td>${known(S[0])?"":(100*enter).toFixed(2)+"%"}</td></tr>`}
  h+="</table>"}
 return h}
function table(title,fn){let h=`<div><div class="gt">${title}</div><table class="g">`;for(let i=0;i<13;i++){h+="<tr>";for(let j=0;j<13;j++)h+=fn(i*13+j);h+="</tr>"}return h+"</table></div>"}
function gridOf(n,key,title){const r=reach(n,key);return table(title,c=>{const op=dim?Math.max(0.08,r[c]/1000):1;
 const inner=key=="ref"?n.g.s[c].map((x,k)=>`<i style="width:${x/10}%;background:${KCOL[k]}"></i>`).join("")
  :n.p[key.slice(2)].s[c].map((x,k)=>`<i style="width:${x/10}%;background:${color(n.acts[k],n.acts)}"></i>`).join("");
 return `<td data-c="${c}"><div class="bar" style="opacity:${op}">${inner}</div><b>${cname(c)}</b></td>`})}
function diffGrid(n,x,y){const rx=reach(n,x),ry=reach(n,y);return table(`${sname(x)} − ${sname(y)}：${QN[q]}の差（点）`,c=>{
 const v=qv(k4(n,x,c))-qv(k4(n,y,c)),op=dim?Math.max(0.08,Math.max(rx[c],ry[c])/1000):1,a=Math.pow(Math.min(1,Math.abs(v)),0.6);
 const bg=v>0?`rgba(200,40,40,${a})`:`rgba(30,90,180,${a})`,t=Math.abs(v)>=0.03?(v>0?"+":"−")+Math.round(100*Math.abs(v)):"";
 return `<td data-c="${c}"><div class="bar" style="opacity:${op};background:${bg}"></div><b>${cname(c)}</b><u>${t}</u></td>`})}
function pick(name,value,keys){return `<select name="${name}">`+keys.map(k=>`<option value="${k}" ${k==value?"selected":""}>${sname(k)}</option>`).join("")+"</select>"}
function render(){if(mode=="sum"&&REF){document.getElementById("main").innerHTML=modeCtl()+summary();side();return}
 const n=D.nodes[cur],g=n.g,src=sources(n);
 let crumbs=[`<span data-go="0">root</span>`],p=[];for(const a of n.path){const node=D.nodes[find(p)];p=p.concat([a]);crumbs.push(`<span data-go="${find(p)}">${node.actor} ${aname(a)}</span>`)}
 let h=`<div class="crumbs">${crumbs.join(" → ")}</div><h2>${n.actor} の手番</h2>`;
 h+=`<div class="note">この線の到達確率（概算。札の重なりを見ない）：${L.map(l=>l+" "+n.p[l].lp).join(" / ")}${g?" ・ "+REF+" "+g.lp.toFixed(4):""}</div>`;
 if(n.m)h+=`<div class="note">このnodeの行動の選択肢：${MS[n.m[0]]||n.m[0]}${n.m[1]?"（借りた元："+n.m[1]+"）":""}</div>`;
 h+=`<div class="kids">次の行動：`+n.acts.map(a=>`<button ${a in n.kids?`data-go="${n.kids[a]}"`:"disabled title='ここで終わる（flopへ行く、または全員が降りる）'"} style="border-left:6px solid ${color(a,n.acts)}">${aname(a)}</button>`).join("")+"</div>";
 h+=modeCtl();
 const x=src.includes(dx)?dx:src[REF?0:L.length-1],y=src.includes(dy)?dy:src[REF?L.length-1:0];
 if(mode=="side")h+=`<div class="ctl">解：`+L.map(l=>`<label><input type="checkbox" name="shown" value="${l}" ${shown.has(l)?"checked":""}> ${l}</label>`).join("")+"</div>";
 else h+=`<div class="ctl">${pick("dx",x,src)} − ${pick("dy",y,src)} 量：<select name="q">`+Object.keys(QN).map(k=>`<option value="${k}" ${k==q?"selected":""}>${QN[k]}</option>`).join("")+`</select><span class="note">赤は左の方が多い手、青は少ない手。3点より小さい差は数字を省く。</span></div>`;
 h+=`<div class="legend">`+n.acts.map(a=>`<span><i style="background:${color(a,n.acts)}"></i>${aname(a)}</span>`).join("")+"</div>";
 h+=`<table class="f"><tr><th>自分のrangeでの頻度</th>`+n.acts.map(a=>`<th>${aname(a)}</th>`).join("")+"</tr>";
 for(const l of L)h+=`<tr><td>${l}</td>`+n.p[l].freq.map(v=>`<td>${pct(v)}</td>`).join("")+"</tr>";
 h+="</table>";let tail="";
 if(g){h+=`<table class="f"><tr><th>${REF}のrangeでの頻度</th>`+KIND.map(k=>`<th>${k}</th>`).join("")+`<th>${REF}との距離</th></tr>`;
  for(const l of L)h+=`<tr><td>${l}</td>`+kfreq(n,"p:"+l).map(v=>`<td>${pct(v)}</td>`).join("")+`<td>${g.d[l].toFixed(4)}</td></tr>`;
  h+=`<tr><td>${REF}</td>`+kfreq(n,"ref").map(v=>`<td>${pct(v)}</td>`).join("")+"<td></td></tr></table>";
  h+=`<div class="note">${REF}のnode：${g.history}（${GN[g.group]||g.group}）${g.same?"":" ・ 行動の種類の並びが、こちらの木と違う"}。距離は、${dnote()}で、手の種類ごとの確率の差の半分を、${REF}のrangeで平均したもの。</div>`;
  h+=`<table class="f"><tr><th>${REF}の行動</th>`+g.acts.map(a=>`<th>${a}</th>`).join("")+`</tr><tr><td>頻度</td>`+xfreq(n).map(v=>`<td>${pct(v)}</td>`).join("")+"</tr></table>";
  const cmp=x!="ref"?x:y,bad=cmp=="ref"?[]:worst(n,cmp);
  if(bad.length){tail=`<h3>${REF}との差が大きい手（${sname(cmp)}）</h3><table class="f"><tr><th>手</th><th>距離への寄与</th>`+src.map(k=>`<th>${sname(k)}：fold / call / raise / all-in（%）</th>`).join("")+"</tr>";
   for(const [c,v] of bad)tail+=`<tr><td>${cname(c)}</td><td>${v.toFixed(4)}</td>`+src.map(k=>`<td>${k4(n,k,c).map(p=>Math.round(100*p)).join(" / ")}</td>`).join("")+"</tr>";
   tail+="</table>"}}
 else if(REF)h+=`<div class="note">このnodeは、${REF}の参照に無い。</div>`;
 h+=`<div class="grids">`;
 if(mode=="side"){for(const l of L)if(shown.has(l))h+=gridOf(n,"p:"+l,l);if(g)h+=gridOf(n,"ref",REF+"（4種類）")}
 else h+=diffGrid(n,x,y)+gridOf(n,x,sname(x))+gridOf(n,y,sname(y));
 document.getElementById("main").innerHTML=h+"</div>"+tail;side()}
function side(){let h="";
 if(REF){const all=refNodes(),G=all.filter(([n])=>(!fSeat||n.actor==fSeat)&&(!fGroup||n.g.group==fGroup));
  const key={lp:n=>n.g.lp,d:n=>n.g.d[L[0]],c:n=>n.g.lp*n.g.d[L[0]]}[sortKey];G.sort((a,b)=>key(b[0])-key(a[0]));
  const opt=(v,t,s)=>`<option value="${v}" ${v==s?"selected":""}>${t}</option>`;
  h+=`<div class="ctl">並べ方：<select name="sort">`+opt("lp","到達確率",sortKey)+opt("d",`距離（${L[0]}）`,sortKey)+opt("c","全体の距離への寄与",sortKey)+"</select></div>";
  h+=`<div class="ctl">席：<select name="fseat">`+opt("","全部",fSeat)+[...new Set(all.map(([n])=>n.actor))].map(s=>opt(s,s,fSeat)).join("")+`</select>種類：<select name="fgroup">`+opt("","全部",fGroup)+Object.keys(GN).map(k=>opt(k,GN[k],fGroup)).join("")+"</select></div>";
  h+=`<div class="note">${REF}との距離（node ${G.length}個、到達確率で重み付け）<br>`+L.map(l=>l+" "+wsum(G,l).toFixed(4)).join("<br>")+`</div><b>${REF}のnode</b>`;
  for(const [n,i] of G)h+=`<div data-go="${i}" class="${i==cur&&mode!="sum"?"cur":""}">${n.actor}: ${n.g.history}<br><span class="note">p=${n.g.lp.toFixed(4)} ・ 距離 ${L.map(l=>n.g.d[l].toFixed(3)).join(" / ")}</span></div>`}
 else{const l=L[L.length-1];h+=`<b>到達確率の高いnode（${l}）</b>`;
  for(const [n,i] of D.nodes.map((n,i)=>[n,i]).sort((a,b)=>b[0].p[l].lp-a[0].p[l].lp).slice(0,120)){
   let s=[],p=[];for(const a of n.path){s.push(D.nodes[find(p)].actor+" "+aname(a));p=p.concat([a])}
   h+=`<div data-go="${i}" class="${i==cur?"cur":""}">${n.actor}: ${s.join(", ")||"root"}<br><span class="note">p=${n.p[l].lp}</span></div>`}}
 document.getElementById("side").innerHTML=h}
document.addEventListener("click",e=>{const t=e.target.closest("[data-go]");if(t){cur=+t.dataset.go;if(mode=="sum")mode="side";render()}});
document.addEventListener("change",e=>{const t=e.target;if(t.name=="sort"||t.name=="fseat"||t.name=="fgroup"){if(t.name=="sort")sortKey=t.value;else if(t.name=="fseat")fSeat=t.value;else fGroup=t.value;side();return}
 if(t.name=="mode")mode=t.value;else if(t.id=="dim")dim=t.checked;else if(t.id=="split"){split=t.checked;measure()}
 else if(t.name=="shown"){if(t.checked)shown.add(t.value);else shown.delete(t.value)}else if(t.name=="dx")dx=t.value;else if(t.name=="dy")dy=t.value;else if(t.name=="q")q=t.value;else return;render()});
const tip=document.getElementById("tip");
document.addEventListener("mousemove",e=>{const td=e.target.closest("td[data-c]");if(!td||mode=="sum"){tip.style.display="none";return}
 const c=+td.dataset.c,n=D.nodes[cur],src=sources(n);
 let h=`<b>${cname(c)}</b><table class="f"><tr><th></th>`+L.map(l=>`<th>${l}</th>`).join("")+"</tr>";
 h+=`<tr><td>range</td>`+L.map(l=>`<td>${(n.p[l].r[c]/10).toFixed(1)}%</td>`).join("")+"</tr>";
 n.acts.forEach((a,k)=>{h+=`<tr><td>${aname(a)}</td>`+L.map(l=>`<td>${(n.p[l].s[c][k]/10).toFixed(1)}%</td>`).join("")+"</tr>"});h+="</table>";
 if(n.g){h+=`<table class="f"><tr><th></th>`+src.map(k=>`<th>${sname(k)}</th>`).join("")+"</tr>";
  h+=`<tr><td>range</td>`+src.map(k=>`<td>${(reach(n,k)[c]/10).toFixed(1)}%</td>`).join("")+"</tr>";
  KIND.forEach((name,k)=>{h+=`<tr><td>${name}</td>`+src.map(s=>`<td>${pct(k4(n,s,c)[k])}</td>`).join("")+"</tr>"});h+="</table>";
  h+=`<table class="f"><tr><th>${REF}の行動</th><th>頻度</th>${n.g.e?"<th>EV（"+REF+"の単位、foldとの差）</th>":""}</tr>`;
  n.g.acts.forEach((a,k)=>{h+=`<tr><td>${a}</td><td>${(n.g.x[c][k]/10).toFixed(1)}%</td>${n.g.e?"<td>"+(n.g.e[c]?num(n.g.e[c][k]):"")+"</td>":""}</tr>`});h+="</table>";
  if(n.v){const vl=L.filter(l=>n.v[l]);h+=`<table class="f"><tr><th>こちらの行動の値（賞金の単位、foldとの差）</th>`+vl.map(l=>`<th>${l}</th>`).join("")+"</tr>";
   n.acts.forEach((a,k)=>{h+=`<tr><td>${aname(a)}</td>`+vl.map(l=>`<td>${num(n.v[l][c][k])}</td>`).join("")+"</tr>"});h+="</table>"}}
 tip.innerHTML=h;tip.style.display="block";tip.style.left=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-4)+"px";tip.style.top=Math.min(e.clientY+14,innerHeight-tip.offsetHeight-4)+"px"});
render();
</script></body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seats", required=True, help="seat names in the profiles' seat order, comma separated")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", nargs="+", help="reference JSON (the file reference_distance.py reads)")
    parser.add_argument("--reference-label", default="参照", help="how the page names the reference")
    parser.add_argument("--bb-chips", type=int, default=1000, help="chips per big blind in the action labels")
    parser.add_argument("--values", action="append", default=[], metavar="LABEL=NODE_EV",
                        help="node_ev_cards dump of a profile (JSON or .gz): its action values at the reference's nodes")
    parser.add_argument("--menu-sources", type=Path, metavar="NODES.json",
                        help="nodes.json of ../../w-wizard-icm-20261119/scripts/w_tree.py: where every menu comes from")
    parser.add_argument("profiles", nargs="+", metavar="LABEL=PROFILE")
    args = parser.parse_args()
    seats = args.seats.split(",")
    profiles = []
    for spec in args.profiles:
        label, _, path = spec.partition("=")
        if not path:
            raise SystemExit(f"expected LABEL=PROFILE, got {spec!r}")
        profiles.append((html.escape(label), wc.load_profile(path)))
    reference = {}
    if args.reference:
        classes, nodes = wc.load_reference(args.reference)
        records, missing = rd.records_of(classes, nodes, profiles[0][1])
        reference = reference_nodes(records)
    labels = [label for label, _ in profiles]
    values = {}
    for spec in args.values:
        label, _, path = spec.partition("=")
        if html.escape(label) not in labels:
            raise SystemExit(f"--values {spec!r}: no profile with this label")
        values[html.escape(label)] = load_values(path)
    sources = {}
    if args.menu_sources:
        for entry in json.loads(args.menu_sources.read_text(encoding="utf-8"))["nodes"]:
            sources[tuple(entry["path"])] = [entry["source"], entry.get("donor") or ""]
        if set(sources) != set(profiles[0][1]):
            raise SystemExit(f"{args.menu_sources}: its nodes are not the profiles' nodes")
    if reference:
        print(f"replayed {len(records)} of {len(nodes)} reference nodes onto {len(reference)} nodes of the tree"
              + (f"; not replayed: {', '.join(missing)}" if missing else ""))
    data = {
        "labels": labels, "ref": html.escape(args.reference_label) if reference else None,
        "bb": args.bb_chips, "nodes": list(build(profiles, seats, reference, values, sources)),
    }
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(PAGE.replace("__DATA__", text), encoding="utf-8", newline="\n")
    print(f"{args.out}: {len(data['nodes'])} nodes, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
