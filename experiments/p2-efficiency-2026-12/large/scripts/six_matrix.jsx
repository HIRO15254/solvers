import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { PreflopMatrix } from '../../../../web/src/components/PreflopResults';
import { PotAmount } from '../../../../web/src/components/ResultMatrix';
import { Button, Select, Tabs } from '../../../../web/src/cryst';
import { actionColors } from '../../../../web/src/lib/actions';
import { percent } from '../../../../web/src/lib/format';
import { ALL_CLASSES } from '../../../../web/src/lib/range';
import '../../../../web/src/styles.css';

export const classes = ALL_CLASSES;
export const seats = ['BTN','SB','BB','UTG','HJ','CO'];
export const combos = classes.map(c => c.endsWith('s') ? 4 : c.endsWith('o') ? 12 : 6);
export function label(action) {
  if (action.startsWith('call:')) return 'call';
  if (action.endsWith(':all-in')) return 'all-in';
  return action.replace('raise-to:', 'raise to ');
}

// Like Solution::range: a seat's own earlier actions condition its reach, not its opponents'.
function decision({ path, lookup, probability, actionEv, evalProbability }) {
  const weights = seats.map(() => new Float64Array(classes.length).fill(1));
  const paid = [0,1,1,0,0,0]; // The BB ante is dead money, not a live bet.
  const cards = [];
  let pot = 3, current;
  for (let i = 0; i <= path.length; i++) {
    const history = path.slice(0,i);
    current = lookup(history);
    if (!current) break;
    const { actions, actor } = current;
    const totals = actions.map(() => 0);
    let mass = 0;
    const chosen = actions.indexOf(path[i]);
    for (let h=0; h<classes.length; h++) {
      const w = weights[actor][h] * combos[h];
      mass += w;
      for (let a=0; a<actions.length; a++) totals[a] += w * probability(current,h,a);
      if (chosen !== -1) weights[actor][h] *= probability(current,h,chosen);
    }
    cards.push({ history, pot, actor:seats[actor], actions, chosen,
      frequencies:totals.map(total => mass ? percent(total/mass) : '?') });
    if (chosen !== -1) {
      const [kind, amount] = path[i].split(':');
      const delta = kind === 'call' ? Number(amount) : kind === 'raise-to' ? Number(amount)-paid[actor] : 0;
      paid[actor] += delta;
      pot += delta;
    }
  }
  const actor = current && seats[current.actor];
  const ranges = new Map(seats.map((seat,s) => [seat,new Map(classes.map((c,h) => [c,{weight:weights[s][h]}]))]));
  const strategy = new Map(), values = new Map();
  if (current) classes.forEach((name,h) => {
    const probabilities = current.actions.map((_,a) => probability(current,h,a));
    const action_ev = current.actions.map((_,a) => {
      const v = actionEv(current,h,a);
      return Number.isFinite(v) ? v : null;
    });
    strategy.set(name,{weight:weights[current.actor][h],probabilities});
    // Both light and formal evaluations use the average profile at the EV snapshot.
    let total=0, sum=0;
    if (evalProbability) for (let a=0; a<action_ev.length; a++) {
      const p=evalProbability(current,h,a);
      if (p && action_ev[a] == null) { total=0; break; }
      total+=p;
      sum+=p*action_ev[a];
    }
    values.set(name,{action_ev,ev:total>0 ? sum/total : null});
  });
  return { cards, node:{row:{actor,actions:current?.actions.map(label) ?? []},ranges,strategy,values} };
}

function exportStrategy(node, t, mode) {
  const rows = [['seat','class','reach',...node.row.actions]];
  for (const [name,s] of node.strategy) rows.push([node.row.actor,name,s.weight,...s.probabilities]);
  const url = URL.createObjectURL(new Blob([rows.map(row=>row.join(',')).join('\n')+'\n'],{type:'text/csv'}));
  const a=document.createElement('a');
  a.href=url;
  a.download=`large-${t}-${mode}-${node.row.actor}.csv`;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function LiveResults(props) {
  const { cards, node } = props.data;
  const [selected,setSelected] = useState('AA');
  const [preview,setPreview] = useState(null);
  const [view,setView] = useState('strategy');
  const [rangeSeat,setRangeSeat] = useState('');
  const actor = node.row.actor;
  const tab = actor ? view : 'range';
  const seat = tab==='range' && rangeSeat || actor || cards.at(-1).actor;
  const summary = { action_ev:true, utility_unit:'BB', seats:props.rootSeats };
  const [overlay,setOverlay] = useState('');
  const frequency = tab==='strategy' && node.row.actions.includes(overlay) ? overlay : '';
  const matrix = React.useRef(null);
  React.useLayoutEffect(() => {
    const grid = matrix.current.querySelector('.hand-grid');
    if (!frequency) return;
    const index=node.row.actions.indexOf(frequency);
    const cells=grid.querySelectorAll('.hand-cell');
    cells.forEach((cell,i) => cell.dataset.frequency=percent(node.strategy.get(classes[i]).probabilities[index]));
    return () => cells.forEach(cell=>delete cell.dataset.frequency);
  },[node,frequency]);
  return <>
    <div className="row wrap" style={{gap:12}}>
      <strong>Preflop · approximate</strong>
      <span>{props.t.toLocaleString()} iterations · 500 first pass</span>
      <span>{props.count.toLocaleString()} / 5,719 nodes stored</span>
      {props.evaluation && <span>NashConv {props.evaluation.nash.toPrecision(3)} BB</span>}
      <span className="grow" />
      <Button variant="outline" icon="download" disabled={!actor} onClick={()=>exportStrategy(node,props.t,props.mode)}>Export strategy</Button>
    </div>
    <div className="history" aria-label="Preflop action path">
      {cards.map(({actor,history,actions,chosen,frequencies,pot},i)=>{
        const colors=actionColors(actions.map(label));
        return <div className="history-card node" key={i} aria-current={chosen===-1?'step':undefined}>
          <div className="history-head"><span>{actor}</span><span className="meta muted"><PotAmount value={pot} bbChips={1}/></span></div>
          {chosen!==-1 && <button className="act-btn" onClick={()=>props.go(history)}>Back to {history.length ? actor : 'root'}</button>}
          {actions.map((a,j)=><button key={a} className="act-btn" aria-pressed={chosen===j} onClick={()=>props.go([...history,a])}>
            <span className="swatch" style={{background:colors[j]}}/>{label(a)}<span className="grow"/><span className="mono">{frequencies[j]}</span>
          </button>)}
        </div>;
      })}
    </div>
    <div className="row wrap" style={{gap:12}}>
      {actor ? <Tabs variant="pill" value={tab} onValueChange={setView} items={['Strategy','Range','EV'].map(label=>({id:label.toLowerCase(),label}))}/>
        : <strong>Terminal range · no further Preflop actions</strong>}
      {tab==='range' && <div style={{width:110}}><Select size="sm" aria-label="Range seat" value={seat} onValueChange={setRangeSeat} options={seats.map(value=>({label:value,value}))}/></div>}
      {tab==='strategy' && <div style={{width:145}}><Select size="sm" aria-label="セル内の頻度" value={frequency || 'mix'} onValueChange={v=>setOverlay(v==='mix'?'':v)} options={[{label:'Action mix',value:'mix'},...node.row.actions.map(value=>({label:value,value}))]}/></div>}
      <span className="muted meta">{tab==='strategy'?'色の幅は各行動の頻度。履歴はリーチ加重。':tab==='range'?'高さは各コンボの到達確率。':'平均戦略の評価 EV（BB）。'} {props.evNote} · ? = 未取得</span>
      <span className="grow"/>
      <div style={{width:118}}><Select size="sm" aria-label="席へ移動" value="jump" onValueChange={v=>{if(v!=='jump')props.go(props.shortcuts[Number(v)].history);}} options={[{label:'First in',value:'jump'},...props.shortcuts.map((n,i)=>({label:n.actor===2?'BB · SB check':seats[n.actor],value:String(i)}))]}/></div>
      {!!props.path.length && <Button variant="outline" size="sm" onClick={()=>props.go(props.path.slice(0,-1))}>1手戻る</Button>}
    </div>
    <div ref={matrix} onPointerOver={e=>{
      const cell=e.target.closest('.hand-cell');
      setPreview(cell && e.pointerType!=='touch' ? cell.querySelector('.label').textContent : null);
    }} onPointerLeave={()=>setPreview(null)}>
      <PreflopMatrix node={node} summary={summary} seat={seat} tab={tab} selected={preview ?? selected} onSelect={setSelected}/>
    </div>
  </>;
}

const root=createRoot(document.getElementById('live-results'));
export function renderResults(props) {
  root.render(<LiveResults {...props} data={decision(props)}/>);
}
