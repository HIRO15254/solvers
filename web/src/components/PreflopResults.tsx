import { useEffect, useState } from "react";
import { api, saveBlob } from "../api/client";
import type { MwSolSummary, RunSummary } from "../api/types";
import { Button, Card, CardContent, Icon, Select, Tabs } from "../cryst";
import { actionColors } from "../lib/actions";
import { integer, percent, significant } from "../lib/format";
import { loadPreflopNode, type PreflopNode } from "../lib/preflopResults";
import { ALL_CLASSES } from "../lib/range";
import { KeyValue, Notice } from "./common";
import { evTint, Legend, MixBar, PotAmount, Segments } from "./ResultMatrix";

const percentage = (value: number | null | undefined) => value == null ? "?" : percent(value, 1);
const amount = (value: number | null | undefined) => value == null ? "?" : significant(value);

export function PreflopResults({ run }: { run: RunSummary }) {
  const [summary, setSummary] = useState<MwSolSummary>();
  const [ancestors, setAncestors] = useState<PreflopNode[]>([]);
  const [history, setHistory] = useState("");
  const [node, setNode] = useState<PreflopNode>();
  const [error, setError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [selected, setSelected] = useState("AA");
  const [view, setView] = useState("strategy");
  const [rangeSeat, setRangeSeat] = useState("");

  useEffect(() => {
    api.solution<MwSolSummary>(run.runId, "summary").then(setSummary).catch((e) => setError((e as Error).message));
  }, [run.runId]);

  useEffect(() => {
    if (!summary || node) return;
    let live = true;
    loadPreflopNode(run.runId, history, summary.action_ev).then((next) => {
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
  const evaluation = summary?.trunk.evaluation;
  const decision = node?.row.kind === "action";
  const tab = decision ? view : "range";
  const seat = tab === "range" && node?.ranges.has(rangeSeat) ? rangeSeat : node?.row.actor ?? node?.ranges.keys().next().value;
  return (
    <main className="page-body padded stack" style={{ gap: 16 }}>
      {error && <Notice variant="destructive" title="Cannot load Preflop solution" description={error} />}
      {exportError && <Notice variant="destructive" title="Cannot export strategy" description={exportError} />}
      {summary && (
        <div className="row wrap" style={{ gap: 12 }}>
          <strong>Preflop · approximate</strong>
          <span>{integer(summary.iterations)} iterations · {integer(summary.trunk.pass1_iterations)} first pass</span>
          <span>{integer(summary.stored_nodes)} / {integer(summary.nodes)} nodes stored</span>
          {evaluation && <span>NashConv {amount(evaluation.nash_conv)} {summary.utility_unit}</span>}
          <span className="grow" />
          <Button variant="outline" icon="download" disabled={!node?.strategy.size} onClick={exportCsv}>Export strategy</Button>
        </div>
      )}
      <div className="history" aria-label="Preflop action path">
        {path.map(({ row, frequencies }, index) => {
          const colors = actionColors(row.actions);
          const current = row.history === history;
          const next = path[index + 1]?.row.history;
          return (
            <div key={row.history} className="history-card node" aria-current={current ? "step" : undefined}>
              <div className="history-head">
                <span>{row.actor ?? "Terminal"}</span>
                {row.pot !== null && <span className="meta muted"><PotAmount value={row.pot} bbChips={run.display?.bbChips ?? 1000} /></span>}
              </div>
              {!current && <button type="button" className="act-btn" onClick={() => go(index)}>Back to {row.history || "root"}</button>}
              {row.actions.map((action, a) => (
                <button type="button" className="act-btn" key={action} disabled={!row.children[a]}
                  aria-pressed={row.children[a] === next && next !== undefined} onClick={() => go(index, row.children[a])}>
                  <span className="swatch" style={{ background: colors[a] }} />
                  {action}<span className="grow" /><span className="mono">{percentage(frequencies.get(action))}</span>
                </button>
              ))}
            </div>
          );
        })}
      </div>
      {!node && !error && <Icon name="loader-2" className="spin muted" />}
      {node && summary && (
        <>
          <div className="row wrap" style={{ gap: 12 }}>
            {decision ? (
              <Tabs variant="pill" value={tab} onValueChange={setView}
                items={[{ id: "strategy", label: "Strategy" }, { id: "range", label: "Range" },
                  ...(summary.action_ev ? [{ id: "ev", label: "EV" }] : [])]} />
            ) : <strong>Terminal range · no further Preflop actions</strong>}
            {tab === "range" && seat && <div style={{ width: 120 }}>
              <Select size="sm" aria-label="Range seat" value={seat} onValueChange={setRangeSeat}
                options={[...node.ranges.keys()].map((position) => ({ label: position, value: position }))} />
            </div>}
            <span className="muted meta">{tab === "strategy" ? "Colors show each class’s action mix. The path shows weighted frequencies." :
              tab === "ev" ? `Actor EV from the start of the hand (${summary.utility_unit}).` : "Height shows reach weight per combination."}
              {" "}? = unknown or not stored, not zero.</span>
          </div>
          {decision && !node.row.stored && <Notice variant="warning" title="No strategy stored at this node"
            description="You can still inspect the path and any known reach weights." />}
          {seat && <PreflopMatrix node={node} summary={summary} seat={seat} tab={tab} selected={selected} onSelect={setSelected} />}
        </>
      )}
    </main>
  );
}

export function PreflopMatrix({ node, summary, seat, tab, selected, onSelect }: {
  node: PreflopNode;
  summary: MwSolSummary;
  seat: string;
  tab: string;
  selected: string;
  onSelect: (name: string) => void;
}) {
  const actor = node.row.actor === seat;
  const colors = actionColors(node.row.actions);
  const strategy = actor ? node.strategy.get(selected) : undefined;
  const range = node.ranges.get(seat);
  const value = actor ? node.values.get(selected) : undefined;
  let span = 0;
  if (tab === "ev") for (const entry of node.values.values()) {
    if (entry.ev != null) span = Math.max(span, Math.abs(entry.ev));
  }
  return (
    <div className="row wrap" style={{ alignItems: "flex-start", gap: 16 }}>
      <Card className="matrix-card" aria-label={`${seat} ${tab} matrix`}>
        <CardContent className="stack" style={{ gap: 12 }}>
          <div className="hand-grid large">
            {ALL_CLASSES.map((name) => {
              const weight = range?.get(name)?.weight;
              const mix = tab === "strategy" ? node.strategy.get(name)?.probabilities : undefined;
              const ev = tab === "ev" ? node.values.get(name)?.ev : undefined;
              const tint = ev == null ? null : evTint(ev, -span, span);
              const label = tab === "range" ? percentage(weight) : tab === "ev" ? amount(ev) : !mix ? "?" : weight === 0 ? "0%" : "";
              return (
                <button type="button" key={name} className={`hand-cell${label !== "?" ? " on" : ""}${(mix && weight !== 0) || tint?.strong ? " strong" : ""}`}
                  style={tint ? { background: tint.background } : undefined} aria-pressed={selected === name} onClick={() => onSelect(name)}>
                  {mix && <span className="fill stacked" style={{ height: "100%", opacity: weight === 0 ? 0.2 : 1 }}>
                    <Segments values={mix} colors={colors} />
                  </span>}
                  {tab === "range" && weight != null && <span className="fill" style={{ height: `${weight * 100}%`, opacity: 0.45 }} />}
                  <span className="label">{name}</span><span className="value">{label}</span>
                </button>
              );
            })}
          </div>
          {tab === "strategy" && <div className="row wrap legend">
            <Legend items={node.row.actions.map((label, i) => ({ label, color: colors[i]! }))} />
          </div>}
        </CardContent>
      </Card>
      <Card className="side-card">
        <CardContent className="stack" style={{ gap: 12 }}>
          <h2 className="class-title">{seat} · {selected}</h2>
          <KeyValue label="Reach weight">{percentage(range?.get(selected)?.weight)}</KeyValue>
          {actor && <>
            {strategy?.weight === 0 && <span className="muted meta">
              Zero reach. The saved mix can be an untrained default; it does not contribute to action frequencies.
            </span>}
            {summary.action_ev ? <KeyValue label={`Class EV (${summary.utility_unit})`}>{amount(value?.ev)}</KeyValue> :
              <span className="muted meta">Class and action EV were not saved.</span>}
            {strategy ? <MixBar shares={strategy.probabilities} colors={colors} label={`${selected} strategy`} /> :
              <span className="muted">No strategy stored for this class.</span>}
            {node.row.actions.map((action, i) => (
              <div className="row" key={action} style={{ gap: 8 }}>
                <span className="swatch" style={{ background: colors[i] }} />{action}<span className="grow" />
                <span className="mono">{percentage(strategy?.probabilities[i])}</span>
                {summary.action_ev && <span className="mono">EV {amount(value?.action_ev[i])}</span>}
              </div>
            ))}
          </>}
          {summary.seats.length > 0 && <>
            <h3 className="overline">Root evaluation · {summary.utility_unit}</h3>
            {summary.seats.map((result) => <KeyValue key={result.seat} label={result.seat}>
              EV {amount(result.profile_ev)} · gain {amount(result.gain)}
            </KeyValue>)}
          </>}
        </CardContent>
      </Card>
    </div>
  );
}
