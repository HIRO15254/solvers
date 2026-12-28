import { useEffect, useState } from "react";
import { api, saveBlob } from "../api/client";
import type { MwSolSummary } from "../api/types";
import { Button, Card, CardContent, EmptyState, Icon, Tabs } from "../cryst";
import { actionColors } from "../lib/actions";
import { integer, percent, significant } from "../lib/format";
import { loadPreflopNode, type PreflopNode } from "../lib/preflopResults";
import { ALL_CLASSES, classCombos } from "../lib/range";
import { convergence } from "../lib/runMeta";
import { InfoHint, KeyValue, Notice } from "./common";
import { ResultHeader, type ResultProps } from "./ResultHeader";
import { evTint, Legend, MixBar, PotAmount, Segments } from "./ResultMatrix";

type Tab = "strategy" | "ev" | "range";
type Side = "overview" | "hand";

const ALL_COMBOS = 1326;

const MODE_NOTE: Record<Tab, string> = {
  strategy: "Cell height shows reach weight (the most frequent class at this node is 100%); color proportions show strategy.",
  ev: "Acting player's EV by class, measured from the start of the hand. Darker means a larger absolute value.",
  range: "Reach weight of each class for the selected seat. Cell height is relative to the most frequent class at this node.",
};

const percentage = (value: number | null | undefined) => value == null ? "?" : percent(value, 1);

/** EVs shown together share their decimals, chosen from the largest of them. */
function evText(value: number | null | undefined, span: number, extra = 0): string {
  if (value == null) return "?";
  const text = value.toFixed((span >= 1000 ? 0 : span >= 100 ? 1 : 2) + extra);
  return Number(text) === 0 ? text.replace("-", "") : text;
}

function evSpan(node: PreflopNode): number {
  let span = 0;
  for (const { ev } of node.values.values()) if (ev != null) span = Math.max(span, Math.abs(ev));
  return span;
}

/** Results list the button first; from four seats on, the seats after the big blind act before it. */
const inActionOrder = <T,>(seats: T[]): T[] => seats.length > 3 ? [...seats.slice(3), ...seats.slice(0, 3)] : seats;

/** Combos that reach the node, weighted by `share`; null if the reach of a class is unknown. */
function reachCombos(rows: Iterable<{ class: string; weight: number | null }>, share: (name: string) => number = () => 1) {
  let total = 0;
  for (const row of rows) {
    if (row.weight === null) return null;
    total += row.weight * classCombos(row.class).length * share(row.class);
  }
  return total;
}

export function PreflopResults({ run, runs }: ResultProps) {
  const [summary, setSummary] = useState<MwSolSummary>();
  const [ancestors, setAncestors] = useState<PreflopNode[]>([]);
  const [history, setHistory] = useState("");
  const [node, setNode] = useState<PreflopNode>();
  const [error, setError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [side, setSide] = useState<Side>("overview");
  const [view, setView] = useState<Tab>("strategy");
  const [rangeSeat, setRangeSeat] = useState("");
  const bbChips = run.display?.bbChips ?? 1000;

  useEffect(() => {
    api.solution<MwSolSummary>(run.runId, "summary").then(setSummary).catch((e) => setError((e as Error).message));
  }, [run.runId]);

  useEffect(() => {
    if (!summary || node) return;
    let live = true;
    loadPreflopNode(run.runId, history).then((next) => {
      if (live) setNode(next);
    }).catch((e) => { if (live) setError((e as Error).message); });
    return () => { live = false; };
  }, [run.runId, history, summary, node]);

  const path = node ? [...ancestors, node] : ancestors;
  const go = (index: number, child?: string) => {
    setError(null);
    setExportError(null);
    const saved = path[index]!;
    setAncestors(path.slice(0, child === undefined ? index : index + 1));
    setHistory(child ?? saved.row.history);
    setNode(child === undefined ? saved : undefined);
  };
  const exportCsv = async () => {
    setExportError(null);
    try {
      const data = await api.solutionCsv(run.runId, "strategy", [history || "root"]);
      saveBlob(data, `${run.runId}-${history || "root"}-strategy.csv`);
    } catch (e) {
      setExportError((e as Error).message);
    }
  };
  const decision = node?.row.kind === "action";
  const tab = decision ? view : "range";
  const seats = node ? inActionOrder([...node.ranges.keys()]) : [];
  const folded = new Set(ancestors.flatMap(({ row }, index) =>
    row.actions[row.children.indexOf(path[index + 1]?.row.history ?? history)] === "fold" ? [row.actor] : []));
  const seat = tab === "range" && seats.includes(rangeSeat) ? rangeSeat
    : node?.row.actor ?? seats.find((position) => !folded.has(position)) ?? seats[0];
  const combos = node && seat ? reachCombos(node.ranges.get(seat)?.values() ?? []) : null;
  return (
    <>
      <ResultHeader run={run} runs={runs}>
        <Button variant="outline" icon="download" disabled={!node?.strategy.size} onClick={exportCsv}>Export</Button>
      </ResultHeader>
      <main className="page-body padded stack" style={{ gap: 16 }}>
        {error && <Notice variant="destructive" title="Cannot load Preflop solution" description={error} />}
        {exportError && <Notice variant="destructive" title="Cannot export strategy" description={exportError} />}
        <nav className="history compact" aria-label="Action history">
          {path.map(({ row, frequencies }, index) => {
            const colors = actionColors(row.actions);
            const next = path[index + 1]?.row.history ?? (node ? undefined : history);
            const taken = next === undefined ? -1 : row.children.indexOf(next);
            if (taken >= 0) return (
              <button type="button" key={row.history} className="history-card" title="Return to this decision" onClick={() => go(index)}>
                <span className="history-head">{row.actor}</span>
                <span className="row nowrap meta" style={{ gap: 6 }}>
                  <span className="swatch" style={{ background: colors[taken] }} />
                  {row.actions[taken]}
                  <span className="mono muted">{percentage(frequencies.get(row.actions[taken]!))}</span>
                </span>
              </button>
            );
            return (
              <div key={row.history} className="history-card node" aria-current="step">
                <div className="history-head">
                  <span>{row.actor ?? "End of Preflop"}</span>
                  {row.pot !== null && <span className="mono meta muted">pot <PotAmount value={row.pot} bbChips={bbChips} /></span>}
                </div>
                {row.actions.length > 0 && <div className="stack" style={{ gap: 2 }}>
                  {row.actions.map((action, a) => (
                    <button type="button" className="act-btn" key={action} disabled={!row.children[a]} onClick={() => go(index, row.children[a])}>
                      <span className="swatch" style={{ background: colors[a] }} />
                      <span className="grow">{action}</span>
                      <span className="mono meta muted">{percentage(frequencies.get(action))}</span>
                    </button>
                  ))}
                </div>}
              </div>
            );
          })}
          {!node && !error && <div className="history-card"><Icon name="loader-2" className="spin muted" /></div>}
        </nav>
        {node && summary && seat && (
          <>
            {decision && !node.row.stored && <Notice variant="warning" title="No strategy stored at this node"
              description="You can still inspect the path and any known reach weights." />}
            <div className="row wrap" style={{ alignItems: "flex-start", gap: 16 }}>
              <Card className="matrix-card" aria-label="Hand matrix">
                <CardContent className="stack" style={{ gap: 12 }}>
                  <div className="row wrap" style={{ gap: 12 }}>
                    {decision && <Tabs variant="pill" value={tab} onValueChange={(value) => setView(value as Tab)}
                      items={[{ id: "strategy", label: "Strategy" }, ...(summary.action_ev ? [{ id: "ev", label: "EV" }] : []),
                        { id: "range", label: "Range" }]} />}
                    {tab === "range" && <Tabs variant="pill" value={seat} onValueChange={setRangeSeat}
                      items={seats.map((position) => ({ id: position, label: position }))} />}
                    <span className="grow" />
                    <span style={{ fontWeight: 500 }}>{decision ? `${node.row.actor} to act` : "No further Preflop actions"}</span>
                    <span className="mono meta muted">
                      {tab === "range" ? `${seat} ` : node.row.pot !== null && <>pot <PotAmount value={node.row.pot} bbChips={bbChips} /> · </>}
                      {combos === null ? "?" : integer(Math.round(combos * 10) / 10)} combos
                    </span>
                  </div>
                  <PreflopGrid node={node} seat={seat} tab={tab} selected={selected}
                    onSelect={(name) => { setSelected(name); setSide("hand"); }} />
                </CardContent>
              </Card>
              <Card className="side-card" aria-label="Details">
                <CardContent className="stack" style={{ gap: 16 }}>
                  <Tabs items={[{ id: "overview", label: "Overview" }, { id: "hand", label: "Hand" }]} value={side}
                    onValueChange={(value) => setSide(value as Side)} />
                  {side === "overview" ? <>
                    <NodeOverview node={node} seats={seats.filter((position) => !folded.has(position))} />
                    <SolutionOverview summary={summary} metric={convergence(run)} />
                  </> : selected === null
                    ? <EmptyState size="sm" icon="pointer" title="Select a class in the grid to view its strategy and EV" />
                    : <HandDetail node={node} summary={summary} seat={seat} name={selected} />}
                </CardContent>
              </Card>
            </div>
          </>
        )}
      </main>
    </>
  );
}

export function PreflopGrid({ node, seat, tab, selected, onSelect }: {
  node: PreflopNode;
  seat: string;
  tab: Tab;
  selected: string | null;
  onSelect: (name: string) => void;
}) {
  const { row } = node;
  const colors = actionColors(row.actions);
  const range = node.ranges.get(seat);
  const span = evSpan(node);
  const top = Math.max(1e-12, ...[...(range?.values() ?? [])].map(({ weight }) => weight ?? 0));
  const shares = row.actions.map((action) => node.frequencies.get(action) ?? null);
  const legend = tab === "strategy" ? row.actions.map((label, a) => ({ color: colors[a]!, label }))
    : tab === "ev" ? [{ color: "var(--success)", label: "EV > 0" }, { color: "var(--destructive)", label: "EV < 0" }]
      : [{ color: "var(--primary)", label: "Reach weight" }];
  return (
    <>
      {tab === "strategy" && shares.every((share) => share !== null) && <MixBar shares={shares} colors={colors}
        label={row.actions.map((label, a) => `${label} ${percentage(shares[a])}`).join(" · ")} />}
      <div className="hand-grid large">
        {ALL_CLASSES.map((name) => {
          const weight = range?.get(name)?.weight;
          const mix = tab === "strategy" ? node.strategy.get(name)?.probabilities : undefined;
          const ev = tab === "ev" ? node.values.get(name)?.ev : undefined;
          const tint = ev == null || weight === 0 ? null : evTint(ev, -span, span);
          // An unknown reach still shows a stored strategy, at full height.
          const height = `${(weight == null ? 1 : weight / top) * 100}%`;
          const unknown = weight === undefined || (weight === null && !mix && ev == null);
          const label = unknown ? "?" : weight === 0 ? "" : tab === "range" ? percentage(weight)
            : tab === "ev" ? evText(ev, span) : mix ? "" : "?";
          return (
            <button type="button" key={name} aria-pressed={selected === name} onClick={() => onSelect(name)}
              className={`hand-cell${!unknown && weight !== 0 ? " on" : ""}${tint?.strong ? " strong" : ""}`}
              style={tint ? { background: tint.background } : undefined}
              title={weight === 0 ? `${name} does not reach this node` : `${name} · reach ${percentage(weight)}`}>
              {mix && <span className="fill stacked" style={{ height }}><Segments values={mix} colors={colors} /></span>}
              {tab === "range" && weight != null && <span className="fill reach" style={{ height }} />}
              <span className="label">{name}</span>
              {label && <span className="value">{label}</span>}
            </button>
          );
        })}
      </div>
      <div className="row wrap legend">
        <Legend items={legend} />
        <span className="muted meta">? = unknown or not stored</span>
        <span className="grow" />
        <InfoHint label="Display" text={MODE_NOTE[tab]} align="end" />
      </div>
    </>
  );
}

/** The node's action totals and how much of the starting hands the seats still in have left. */
function NodeOverview({ node, seats }: { node: PreflopNode; seats: string[] }) {
  const { row } = node;
  const colors = actionColors(row.actions);
  const strategies = [...node.strategy.values()];
  return (
    <>
      {strategies.length > 0 && <div className="data-list">
        <div className="data-head">
          <span className="grow">Action</span>
          <span className="num" style={{ width: 72 }}>Frequency</span>
          <span className="num" style={{ width: 64 }}>Combos</span>
        </div>
        {row.actions.map((action, a) => {
          const frequency = node.frequencies.get(action);
          const combos = reachCombos(strategies, (name) => node.strategy.get(name)!.probabilities[a] ?? 0);
          return (
            <div key={action} className="data-row plain stack" style={{ gap: 6 }}>
              <div className="row" style={{ gap: 12 }}>
                <span className="grow row" style={{ gap: 8, fontWeight: 500 }}>
                  <span className="swatch" style={{ background: colors[a] }} />{action}
                </span>
                <span className="mono num" style={{ width: 72, fontWeight: 600 }}>{percentage(frequency)}</span>
                <span className="mono num muted" style={{ width: 64 }}>{combos === null ? "?" : combos.toFixed(1)}</span>
              </div>
              <span className="share-bar"><span style={{ width: `${(frequency ?? 0) * 100}%`, background: colors[a] }} /></span>
            </div>
          );
        })}
      </div>}
      <div className="data-list">
        <div className="data-head">
          <span className="grow">Range left</span>
          <span className="num" style={{ width: 72 }}>Of all</span>
          <span className="num" style={{ width: 64 }}>Combos</span>
        </div>
        {seats.map((seat) => {
          const combos = reachCombos(node.ranges.get(seat)!.values());
          return (
            <div key={seat} className="data-row plain row" style={{ gap: 12, paddingBlock: 4 }}>
              <span className="grow">{seat}</span>
              <span className="mono num" style={{ width: 72 }}>{percentage(combos === null ? null : combos / ALL_COMBOS)}</span>
              <span className="mono num muted" style={{ width: 64 }}>{combos === null ? "?" : combos.toFixed(1)}</span>
            </div>
          );
        })}
      </div>
    </>
  );
}

function SolutionOverview({ summary, metric }: { summary: MwSolSummary; metric: ReturnType<typeof convergence> }) {
  const { evaluation, pass1_iterations } = summary.trunk;
  const span = Math.max(0, ...summary.seats.map(({ profile_ev }) => Math.abs(profile_ev)));
  return (
    <>
      {summary.seats.length > 0 && <div className="data-list">
        <div className="data-head">
          <span className="grow">Whole hand · {summary.utility_unit}</span>
          <span className="num" style={{ width: 72 }}>EV</span>
          <span className="num" style={{ width: 64 }}>Gain</span>
        </div>
        {inActionOrder(summary.seats).map(({ seat, profile_ev, gain }) => (
          <div key={seat} className="data-row plain row" style={{ gap: 12, paddingBlock: 4 }}>
            <span className="grow">{seat}</span>
            <span className="mono num" style={{ width: 72 }}>{evText(profile_ev, span, 1)}</span>
            <span className="mono num muted" style={{ width: 64 }}>{significant(gain)}</span>
          </div>
        ))}
        <span className="muted meta">Gain is what a seat could still win by changing only its own strategy.</span>
      </div>}
      <div className="stack" style={{ gap: 6 }}>
        <KeyValue label="Iterations">
          {integer(summary.iterations)}{pass1_iterations > 0 && ` + ${integer(pass1_iterations)} first pass`}
        </KeyValue>
        {evaluation && <KeyValue label={metric.label}>{metric.format(evaluation.nash_conv)}</KeyValue>}
        <KeyValue label="Stored nodes">{integer(summary.stored_nodes)} / {integer(summary.nodes)}</KeyValue>
      </div>
    </>
  );
}

export function HandDetail({ node, summary, seat, name }: { node: PreflopNode; summary: MwSolSummary; seat: string; name: string }) {
  const { row } = node;
  const colors = actionColors(row.actions);
  const actor = row.actor === seat;
  const weight = node.ranges.get(seat)?.get(name)?.weight;
  const strategy = actor ? node.strategy.get(name) : undefined;
  const value = actor ? node.values.get(name) : undefined;
  const span = evSpan(node);
  const count = classCombos(name).length;
  return (
    <>
      <div className="row" style={{ alignItems: "baseline", gap: 12 }}>
        <h2 className="mono class-title">{name}</h2>
        <span className="muted">{seat}</span>
      </div>
      <div className="stack" style={{ gap: 6 }}>
        <KeyValue label="Reach weight">{percentage(weight)}</KeyValue>
        <KeyValue label="Combos">{weight == null ? "?" : (weight * count).toFixed(2)} / {count}</KeyValue>
        {actor && summary.action_ev && <KeyValue label={`Class EV (${summary.utility_unit})`}>{evText(value?.ev, span, 1)}</KeyValue>}
      </div>
      {actor && (strategy ? <>
        {strategy.weight === 0 && <span className="muted meta">
          Zero reach. The saved mix can be an untrained default; it does not contribute to action frequencies.
        </span>}
        <MixBar shares={strategy.probabilities} colors={colors}
          label={row.actions.map((action, a) => `${action} ${percentage(strategy.probabilities[a])}`).join(" · ")} />
        <div className="data-list">
          <div className="data-head">
            <span className="grow">Action</span>
            <span className="num" style={{ width: 72 }}>Frequency</span>
            {summary.action_ev && <span className="num" style={{ width: 64 }}>EV</span>}
          </div>
          {row.actions.map((action, a) => (
            <div key={action} className="data-row plain row" style={{ gap: 12, paddingBlock: 4 }}>
              <span className="grow row" style={{ gap: 8, fontWeight: 500 }}>
                <span className="swatch" style={{ background: colors[a] }} />{action}
              </span>
              <span className="mono num" style={{ width: 72, fontWeight: 600 }}>{percentage(strategy.probabilities[a])}</span>
              {summary.action_ev && <span className="mono num" style={{ width: 64 }}>{evText(value?.action_ev[a], span, 1)}</span>}
            </div>
          ))}
        </div>
      </> : <span className="muted">No strategy stored for this class.</span>)}
      {actor && !summary.action_ev && <span className="muted meta">Class and action EV were not saved.</span>}
    </>
  );
}
