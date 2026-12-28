import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, saveBlob } from "../api/client";
import { PRODUCTS, isTerminal, supportedProduct, type ArtifactEntry, type RunEvent, type RunSummary } from "../api/types";
import { Board, KeyValue, Notice, StateBadge } from "../components/common";
import { ConvergenceChart } from "../components/ConvergenceChart";
import {
  Button,
  EmptyState,
  Icon,
  Input,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
} from "../cryst";
import { bytes, clock, integer, seconds, significant } from "../lib/format";
import { activity, convergence, runMeta, savingResult, type RunMeta } from "../lib/runMeta";
import { navigate } from "../route";

type Filter = "all" | "active" | "done";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "active", label: "Running" },
  { id: "done", label: "Finished" },
];

/** RunDetail is keyed by runId. Keep both byte cursors through stop and resume. */
function useRunLog<T>(id: string, terminal: boolean, read: (id: string, from: number) =>
  Promise<{ rows: T[]; nextOffset: number; terminal: boolean }>) {
  const [rows, setRows] = useState<T[]>([]);
  const [error, setError] = useState<string | null>(null);
  const offset = useRef(0);
  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    const poll = async () => {
      let delay = 1500;
      try {
        const page = await read(id, offset.current);
        if (!live) return;
        setError(null);
        offset.current = page.nextOffset;
        if (page.rows.length) setRows((current) => current.concat(page.rows));
        if (page.terminal) return;
        if (page.rows.length >= 1024) delay = 0;
      } catch (error) {
        if (!live) return;
        setError((error as Error).message);
        if (terminal) return;
      }
      timer = window.setTimeout(poll, delay);
    };
    void poll();
    return () => { live = false; clearTimeout(timer); };
  }, [id, terminal, read]);
  return { rows, error };
}

async function eventPage(id: string, offset: number) {
  const { events, ...page } = await api.events(id, offset);
  return { ...page, rows: events };
}

export function RunsPage({ runId, maxConcurrent }: { runId?: string; maxConcurrent?: number }) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [tick, setTick] = useState(0);
  const pollDelay = useRef(15_000);
  const refresh = useCallback(() => setTick((t) => t + 1), []);
  const metas = useMemo(() => new Map(runs.map((run) => [run.runId, runMeta(run)])), [runs]);

  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    const load = async () => {
      try {
        const list = await api.runs();
        if (!live) return;
        pollDelay.current = list.some((run) => !isTerminal(run.state)) ? 2_000 : 15_000;
        setRuns(list.reverse());
        setError(null);
      } catch (e) {
        if (live) setError((e as Error).message);
      }
      if (live) timer = window.setTimeout(load, pollDelay.current);
    };
    void load();
    window.addEventListener("focus", refresh);
    return () => {
      live = false;
      clearTimeout(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [refresh, tick]);

  const shown = runs.filter((run) => {
    if (filter === "active" && isTerminal(run.state)) return false;
    if (filter === "done" && !isTerminal(run.state)) return false;
    const meta = metas.get(run.runId)!;
    const haystack = `${run.runId} ${run.gameKind} ${meta.line} ${meta.name ?? ""} ${meta.board.join("")}`.toLowerCase();
    return haystack.includes(query.toLowerCase());
  });
  const selected = runs.find((run) => run.runId === runId) ?? null;

  return (
    <>
      <header className="page-header">
        <h1>Runs</h1>
        <span className="grow" />
        {maxConcurrent !== undefined && (
          <span className="meta-item">
            <Icon name="cpu" />
            Concurrent runs <span className="mono">{maxConcurrent}</span>
          </span>
        )}
        <Button variant="outline" icon="refresh" onClick={refresh}>
          Refresh
        </Button>
        <Button icon="plus" onClick={() => navigate({ page: "setup" })}>
          New run
        </Button>
      </header>
      <div className="split">
        <section className="split-main">
          <div className="toolbar">
            <div style={{ flex: "0 1 240px", minWidth: 0 }}>
              <Input
                icon="search"
                size="sm"
                placeholder="Search runs"
                aria-label="Search runs"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <Tabs
              variant="pill"
              items={FILTERS}
              value={filter}
              onValueChange={(value) => setFilter(FILTERS.find((f) => f.id === value)?.id ?? "all")}
            />
          </div>
          {error && (
            <div className="toolbar">
              <Notice variant="destructive" className="grow" title="Cannot load runs" description={error} />
            </div>
          )}
          <div className="scroll">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Status</TableHead>
                  <TableHead>run</TableHead>
                  <TableHead>Product · spot</TableHead>
                  <TableHead numeric>iteration</TableHead>
                  <TableHead numeric>NashConv / seats</TableHead>
                  <TableHead numeric>Elapsed</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((run) => {
                  const meta = metas.get(run.runId)!;
                  const nashConv = run.lastProgress?.nash_conv;
                  return (
                    <TableRow
                      key={run.runId}
                      className="clickable"
                      selected={run.runId === runId}
                      onClick={() => navigate({ page: "runs", runId: run.runId })}
                    >
                      <TableCell>
                        <StateBadge state={run.state} />
                      </TableCell>
                      <TableCell>
                        <span className="mono" style={{ fontWeight: 500 }}>
                          {run.runId}
                        </span>
                      </TableCell>
                      <TableCell>
                        <span className="mono muted nowrap">
                          {supportedProduct(run.gameKind) ? PRODUCTS[run.gameKind].label : run.gameKind}
                          {meta.line && ` · ${meta.line}`}{meta.board.length > 0 && ` · ${meta.board.join("")}`}
                        </span>
                      </TableCell>
                      <TableCell numeric>{run.progress !== undefined ? integer(run.progress) : ""}</TableCell>
                      <TableCell numeric>
                        {supportedProduct(run.gameKind) && convergence(run).format(nashConv)}
                        {nashConv !== undefined && meta.generalSum && <span> · general-sum</span>}
                      </TableCell>
                      <TableCell numeric>{run.elapsedSecs !== undefined ? seconds(run.elapsedSecs) : ""}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            {shown.length === 0 && !error && <EmptyState size="sm" icon="list-details" title="No runs" />}
          </div>
        </section>
        {selected && (
          <RunDetail
            key={selected.runId}
            run={selected}
            meta={metas.get(selected.runId)!}
            onChanged={refresh}
          />
        )}
      </div>
    </>
  );
}

function eventText(event: RunEvent): string {
  switch (event.kind) {
    case "state":
      return event.state;
    case "checkpoint":
      return `iteration ${integer(event.sweeps)}`;
    case "stop":
      return event.reason;
    case "notice":
    case "failure":
      return event.message;
  }
}

export function ResultsButton({ run, hasSolution }: { run: RunSummary; hasSolution: boolean }) {
  if (!supportedProduct(run.gameKind) || !isTerminal(run.state) || !hasSolution) return null;
  return (
    <Button variant="outline" size="sm" icon="chart-grid-dots"
      onClick={() => navigate({ page: "results", runId: run.runId })}>
      Results
    </Button>
  );
}

function RunDetail({ run, meta, onChanged }: { run: RunSummary; meta: RunMeta; onChanged: () => void }) {
  const terminal = isTerminal(run.state);
  const { rows: events, error: eventError } = useRunLog(run.runId, terminal, eventPage);
  const { rows: progress, error: progressError } = useRunLog(run.runId, terminal, api.progress);
  const [artifacts, setArtifacts] = useState<ArtifactEntry[] | null>(null);
  const [artifactError, setArtifactError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    const load = async () => {
      try {
        const list = await api.artifacts(run.runId);
        if (!live) return;
        setArtifacts(list);
        setArtifactError(null);
      } catch (error) {
        if (!live) return;
        setArtifactError((error as Error).message);
      }
      if (!terminal) timer = window.setTimeout(load, 2000);
    };
    void load();
    return () => { live = false; clearTimeout(timer); };
  }, [run.runId, terminal]);

  const act = async (action: () => Promise<unknown>) => {
    setActionError(null);
    try {
      await action();
      onChanged();
    } catch (error) {
      setActionError((error as Error).message);
    }
  };

  const last = run.lastProgress ?? progress.at(-1);
  const mw = run.gameKind === "mw-preflop" && last && "phase" in last ? last : undefined;
  const metric = convergence(run);
  const points = useMemo(() => progress
    .filter((row) => Number.isFinite(row.iteration) && Number.isFinite(row.nash_conv))
    .map((row) => ({ x: row.iteration, y: row.nash_conv * metric.scale })), [progress, metric.scale]);
  const product = supportedProduct(run.gameKind) ? PRODUCTS[run.gameKind] : undefined;
  const hasSolution = !!product && !!artifacts?.some((a) => a.name === product.solution);
  const title = `${metric.label}${metric.unit ? ` (${metric.unit})` : ""}`;
  const stopping = savingResult(run.state, events);
  const resources = run.display?.resources;

  return (
    <aside className="split-detail" aria-label="Run details">
      <div className="row" style={{ gap: 8 }}>
        <h2 className="mono detail-title" title={run.runId}>
          {run.runId}
        </h2>
        <StateBadge state={run.state} />
        <span className="grow" />
        {stopping ? (
          <span className="meta-item">
            <Icon name="loader-2" className="spin" />
            Stopping (saving)
          </span>
        ) : (
          !terminal && (
            <Button variant="outline" size="sm" icon="player-stop" onClick={() => act(() => api.cancel(run.runId))}>
              Cancel
            </Button>
          )
        )}
        {terminal && run.resumable && (
          <Button variant="outline" size="sm" icon="player-play" onClick={() => act(() => api.resume(run.runId))}>
            Resume
          </Button>
        )}
        <ResultsButton run={run} hasSolution={hasSolution} />
      </div>
      {actionError && <Notice variant="destructive" title="Action failed" description={actionError} />}
      {run.failure && <Notice variant="destructive" title="Run failed"
        description={<span style={{ whiteSpace: "pre-line" }}>{run.failure}</span>} />}
      {terminal && product && artifacts && !hasSolution && (
        <Notice variant="warning" title="No saved solution" description={`${product.solution} is not available for this run.`} />
      )}
      <div className="row wrap" style={{ gap: 8 }}>
        <strong>{product?.label ?? run.gameKind}</strong>
        {meta.name && <span>{meta.name}</span>}
        <span className="mono muted">{meta.line}</span>
        <Board cards={meta.board} small />
      </div>
      <div className="stats">
        <Stat label="Iterations">{run.progress !== undefined ? integer(run.progress) : "—"}</Stat>
        <Stat label="Elapsed">{run.elapsedSecs !== undefined ? seconds(run.elapsedSecs) : "—"}</Stat>
        {product && <Stat label={metric.label}>{metric.format(last?.nash_conv)}</Stat>}
      </div>
      {meta.generalSum && <span className="muted">General-sum profile; convergence includes incentives.</span>}
      {progressError && <Notice variant="warning" title="Cannot load progress" description={progressError} />}
      {product && <ConvergenceChart title={title} points={points} target={metric.target} unit={metric.unit}
        empty={activity(run.state, events, Date.now())} />}
      {mw && (
        <section className="section">
          <h3 className="overline">Preflop evaluation · {meta.utilityUnit ?? "utility"}</h3>
          <KeyValue label={mw.phase === "first-pass" ? "First pass" : "Final pass"}>iteration {integer(mw.phase_iteration)}</KeyValue>
          <KeyValue label="NashConv">{significant(mw.nash_conv)}</KeyValue>
          {mw.seats.map((seat) => (
            <KeyValue key={seat.seat} label={run.display?.start?.seats.find((s) => s.seat === seat.seat)?.position ?? `Seat ${seat.seat}`}>
              EV {significant(seat.value)} · gain {significant(seat.gain)}
            </KeyValue>
          ))}
          <details>
            <summary className="muted meta">Internal measures</summary>
            <KeyValue label="Held NashConv">{significant(mw.held_nash_conv)}</KeyValue>
            <KeyValue label="Auxiliary NashConv">{significant(mw.auxiliary_nash_conv)}</KeyValue>
            <KeyValue label="Auxiliary held NashConv">{significant(mw.auxiliary_held_nash_conv)}</KeyValue>
          </details>
          <span className="muted meta">Approximate. The stopping target applies only to the final pass.</span>
        </section>
      )}
      <div className="stack" style={{ gap: 6 }}>
        <KeyValue label="Stopping target">{run.display ? run.display.target ?? "None" : "—"}</KeyValue>
        {resources && (
          <>
            <KeyValue label="Nodes">{integer(resources.nodes)}</KeyValue>
            <KeyValue label="Memory estimate">{bytes(resources.memoryEstimateBytes)}</KeyValue>
            {"storage" in resources && <KeyValue label="Storage">{resources.storage}</KeyValue>}
          </>
        )}
        <KeyValue label="Threads">{run.display?.threads ?? "—"}</KeyValue>
        {meta.economics && <KeyValue label="Economics">{meta.economics}</KeyValue>}
        {run.completion && <KeyValue label="Completion reason">{run.completion}</KeyValue>}
      </div>
      <section className="section">
        <h3 className="overline">events</h3>
        {eventError && <Notice variant="warning" title="Cannot load events" description={eventError} />}
        {events.map((event) => (
          <div key={event.seq} className="event-row mono">
            <span className="muted">{event.seq}</span>
            <span className="muted">{clock(event.unixMs)}</span>
            <span style={{ color: event.level === "error" ? "var(--destructive)" : undefined }}>{event.kind}</span>
            <span className="muted event-text">{eventText(event)}</span>
          </div>
        ))}
        {events.length === 0 && <span className="muted">None</span>}
      </section>
      <section className="section">
        <h3 className="overline">artifacts</h3>
        {artifactError && <Notice variant="warning" title="Cannot load artifacts" description={artifactError} />}
        <div className="row wrap" style={{ gap: 6 }}>
          {artifacts?.map((artifact) => (
            <Button
              key={artifact.name}
              variant="outline"
              size="sm"
              icon="download"
              title={bytes(artifact.bytes)}
              onClick={async () => {
                try {
                  saveBlob(await api.artifactBlob(run.runId, artifact.name), artifact.name);
                } catch (error) {
                  setActionError((error as Error).message);
                }
              }}
            >
              {artifact.name}
            </Button>
          ))}
        </div>
      </section>
    </aside>
  );
}

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="stat">
      <span>{label}</span>
      <span className="mono">{children}</span>
    </div>
  );
}
