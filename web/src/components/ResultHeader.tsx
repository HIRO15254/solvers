import type { ReactNode } from "react";
import { PRODUCTS, type RunSummary } from "../api/types";
import { Select } from "../cryst";
import { runMeta } from "../lib/runMeta";
import { navigate } from "../route";
import { ActionColors } from "./ActionColors";

export interface ResultProps {
  run: RunSummary;
  runs: RunSummary[];
}

export function ResultHeader({ run, runs, children }: ResultProps & { children?: ReactNode }) {
  const meta = runMeta(run);
  return (
    <header className="page-header">
      <h1>Results</h1>
      <div style={{ flex: "0 1 280px", minWidth: 0, marginLeft: 8 }}>
        <Select aria-label="Run" size="sm" className="mono" value={run.runId}
          options={runs.map((r) => ({
            value: r.runId,
            label: `${r.runId} · ${PRODUCTS[r.gameKind].label}${r.state !== "completed" ? ` (${r.state})` : ""}`,
          }))}
          onValueChange={(value) => navigate({ page: "results", runId: value })} />
      </div>
      <span className="mono meta muted">{[meta.line, meta.economics].filter(Boolean).join(" · ")}</span>
      <span className="grow" />
      <ActionColors />
      {children}
    </header>
  );
}
