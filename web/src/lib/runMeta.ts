import type { RunEvent, RunState, RunSummary, StartState } from "../api/types";
import { parseBoard } from "./cards";
import { amountDisplay, bb, chipDisplay, seconds, significant } from "./format";

export interface RunMeta {
  name?: string;
  line: string;
  bbChips: number;
  board: string[];
  economics: string;
  start?: StartState;
  generalSum?: boolean;
  utilityUnit?: string;
}

/** Use the daemon's snapshot. Historical runs may lack it; never revalidate a list of runs. */
export function runMeta(run: RunSummary): RunMeta {
  const display = run.display;
  const bbChips = display?.bbChips ?? 1000;
  const line = (display?.line ?? "").replace(/\b([br])(\d+)c\b/g,
    (_, action: string, chips: string) => `${action}${chipDisplay(BigInt(chips), bbChips)}`);
  const stack = amountDisplay(display?.stack, bbChips);
  const economics = display ? [
    stack ? (stack.endsWith("c") ? stack : `${stack}bb`) : null,
    display.economics === "tournament" ? "ICM" : display.rake ? `rake ${bb(display.rake * 100)}%` : "No rake",
  ].filter(Boolean).join(" · ") : "";
  return {
    line, bbChips, economics,
    name: display?.name,
    utilityUnit: display?.utilityUnit,
    generalSum: display?.generalSum,
    board: parseBoard(display?.board ?? "") ?? [],
    start: run.gameKind === "hu-postflop" ? run.display?.start : undefined,
  };
}

/** Both the samples and target use the same axis. A missing denominator never implies heads-up. */
export function convergence(run: RunSummary) {
  const display = run.display;
  const preflop = run.gameKind === "mw-preflop";
  const seats = preflop ? run.lastProgress?.seats?.length ?? display?.start?.seats.length : 2;
  const prizes = display?.utilityUnit === "prizes";
  const base = prizes ? display?.prizePool : display?.utilityUnit === "BB" ? display.start?.pot : undefined;
  const unit = base ? (prizes ? "% prizes" : "% pot") : (display?.utilityUnit ?? "");
  const scale = (base ? 100 / base : 1) / (seats || 1);
  const match = /^(\d+(?:\.\d+)?)(%pot|%prizes|bb|prizes)$/.exec(display?.target ?? "");
  let target: number | null = null;
  if (match && seats) {
    const value = Number(match[1]);
    if (match[2] === (prizes ? "%prizes" : "%pot") && base) target = value;
    if (match[2] === (prizes ? "prizes" : "bb")) target = base ? value * 100 / base : value;
  }
  return {
    label: seats ? (preflop ? "NashConv / seats" : "NashConv / 2") : "NashConv",
    scale, unit, target,
    format: (nashConv?: number) => nashConv === undefined ? "—" : `${significant(nashConv * scale)}${unit.startsWith("%") ? "" : " "}${unit}`.trim(),
  };
}

/** What a run without evaluation points is doing, from the latest event of its current attempt. */
export function activity(state: RunState, events: RunEvent[], now: number): { title: string; description?: string } {
  if (state === "queued") return { title: "Waiting for a free run slot" };
  if (state !== "running") return { title: "No evaluation points" };
  const last = events.at(-1);
  return {
    title: last?.kind === "notice" ? last.message : "Solving",
    description: `No evaluation point yet${last ? ` · ${seconds(Math.max(0, now - last.unixMs) / 1000)}` : ""}`,
  };
}

/** A queued resume still has the previous attempt's stop event. */
export function savingResult(state: RunState, events: RunEvent[]): boolean {
  if (state !== "running") return false;
  const lastState = events.findLastIndex((event) => event.kind === "state");
  const start = events[lastState];
  return start?.kind === "state" && start.state === "running" && events.findLastIndex((event) => event.kind === "stop") > lastState;
}
