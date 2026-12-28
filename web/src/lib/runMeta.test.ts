import { describe, expect, it } from "vitest";
import type { RunDisplay, RunEvent, RunSummary } from "../api/types";
import { activity, convergence, runMeta, savingResult } from "./runMeta";

const run = {
  runId: "cash", configHash: "hash", createdUnixMs: 0, gameKind: "hu-postflop", state: "completed", resumable: false, eventsOffset: 0,
} as const;
const display: RunDisplay = { generalSum: false, utilityUnit: "BB" };

describe("run display snapshot", () => {
  it("uses the prize pool, never the chip pot, for absolute ICM targets and samples", () => {
    const chart = convergence({ ...run, display: { ...display, utilityUnit: "prizes", prizePool: 200, target: "2.5prizes" } });
    expect(chart.target).toBe(1.25);
    expect(chart.format(5)).toBe("1.25 % prizes");
  });

  it("does not label historical runs as cash or infer a heads-up divisor for Preflop", () => {
    const historical = { ...run, gameKind: "mw-preflop" } as const;
    expect(convergence(historical).format(6)).toBe("6");
    expect(runMeta(historical).economics).toBe("");
  });

  it("uses every seat in the Preflop stopping metric and preserves zero", () => {
    const preflop: RunSummary = {
      ...run, gameKind: "mw-preflop", display: { ...display, target: "0.25bb" },
      lastProgress: { phase: "final-pass", phase_iteration: 0, iteration: 15, elapsed_secs: 1,
        nash_conv: 0, held_nash_conv: 0, auxiliary_nash_conv: 0, auxiliary_held_nash_conv: 0,
        seats: [0, 1, 2].map((seat) => ({ seat, value: 0, gain: 0, held_gain: 0, auxiliary_gain: 0 })) },
    };
    expect(convergence(preflop).format(6)).toBe("2 BB");
    expect(convergence(preflop).format(0)).toBe("0 BB");
    expect(convergence(preflop).target).toBe(0.25);
    expect(convergence({ ...preflop, display: { ...display, start: {
      street: "preflop", board: [], seats: [], pot: 1.5, oop: null, ip: null, effective_stack: null, previous_street_aggressor: null,
    } } }).format(0.45)).toBe("10 % pot");
  });

  it("formats stacks, rake and persisted wagers with the table chip scale", () => {
    for (const [bbChips, stack, line, expected, economics] of [
      [1000, "50000c", "BTN r2500c, BB c / BB b1250c, BTN c", "BTN r2.5, BB c / BB b1.25, BTN c", "50bb · rake 5%"],
      [3, "301c", "BTN r6c, BB c / BB b15c, BTN c", "BTN r6c, BB c / BB b15c, BTN c", "301c · rake 5%"],
      [1, 100, "BTN r6c, BB c", "BTN r6, BB c", "100bb · rake 5%"],
    ] as const) {
      const meta = runMeta({ ...run, display: { ...display, bbChips, stack, line, rake: 0.05, generalSum: true } });
      expect(meta.line).toBe(expected);
      expect(meta.economics).toBe(economics);
      expect(meta.generalSum).toBe(true);
    }
  });
});

it("describes a run that has no evaluation point from its current attempt's events", () => {
  const event = { level: "info" } as const;
  const events: RunEvent[] = [
    { ...event, seq: 0, unixMs: 0, kind: "state", state: "running" },
    { ...event, seq: 1, unixMs: 1_000, kind: "notice", message: "Building the table." },
  ];
  expect(activity("queued", [], 0).title).toBe("Waiting for a free run slot");
  expect(activity("running", events.slice(0, 1), 5_000)).toEqual({ title: "Solving", description: "No evaluation point yet · 5.0 s" });
  expect(activity("running", events, 131_000)).toEqual({ title: "Building the table.", description: "No evaluation point yet · 2m 10s" });
  events.push({ ...event, seq: 2, unixMs: 200_000, kind: "state", state: "running" });
  expect(activity("running", events, 201_000).title).toBe("Solving");
  expect(activity("failed", events, 0)).toEqual({ title: "No evaluation points" });
});

it("keeps cancel available for a queued resume even with a previous stop", () => {
  const event = { level: "info", unixMs: 0 } as const;
  const events: RunEvent[] = [{ ...event, seq: 0, kind: "state", state: "running" }, { ...event, seq: 1, kind: "stop", reason: "cancelled" }];
  expect(savingResult("running", events)).toBe(true);
  expect(savingResult("queued", events)).toBe(false);
  events.push({ ...event, seq: 2, kind: "state", state: "running" });
  expect(savingResult("running", events)).toBe(false);
});
