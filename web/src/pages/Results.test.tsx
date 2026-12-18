import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { ProfileReport } from "../api/types";
import { PotAmount } from "../components/ResultMatrix";
import { ProfileDetails, SidePanel } from "./Results";

// The production Cryst bundle requires a browser; these tests exercise the
// profile text and selection rather than the design system's rendering.
vi.mock("../cryst", () => {
  const container = ({ children }: { children?: ReactNode }) => createElement("div", null, children);
  return {
    Card: container, CardContent: container, Button: container, EmptyState: container,
    Icon: container, Select: container, Tabs: container, Alert: container, Badge: container,
    Input: container, Label: container, Popover: container, PopoverContent: container, PopoverTrigger: container,
  };
});

describe("pot amounts", () => {
  it("shows whole chips without a BB suffix for a non-terminating scale", () => {
    expect(renderToStaticMarkup(<PotAmount value={10 / 3} bbChips={3} />)).toBe("10c");
    expect(renderToStaticMarkup(<PotAmount value={1} bbChips={3} />)).toBe("3c");
  });

  it("preserves legacy BB decimal formatting for terminating scales", () => {
    expect(renderToStaticMarkup(<PotAmount value={1.23456789} bbChips={1000} />)).toBe("1.234568 BB");
    expect(renderToStaticMarkup(<PotAmount value={2.5} bbChips={4} />)).toBe("2.5 BB");
  });
});

it("shows the selected non-acting seat's reach and EV without the actor's strategy", () => {
  const node = {
    row: { history: "", kind: "action" as const, street: "flop", actor: "oop" as const, pot: 10,
      actions: ["check"], children: ["x"], child_kinds: ["action" as const], stored: true },
    strategy: [{ history: "", actor: "oop" as const, combo: "AsAh", weight: 0.25, probabilities: [1] }],
    ev: [
      { history: "", seat: "oop" as const, combo: "AsAh", weight: 0.25, ev: 7 },
      { history: "", seat: "ip" as const, combo: "AdAc", weight: 0.75, ev: -3 },
    ],
  };
  const render = (detailSeat: "oop" | "ip") => renderToStaticMarkup(
    <SidePanel node={node} side="hands" setSide={() => {}} selectedClass="AA"
      detailSeat={detailSeat} seatName={(seat) => seat} unit="BB" />,
  ).replaceAll("<!-- -->", "");
  const opponent = render("ip");
  expect(opponent).toContain("0.75 combos");
  expect(opponent).toContain("w 0.750");
  expect(opponent).toContain("-3.00");
  expect(opponent).not.toContain("7.00");
  expect(opponent).not.toContain("Strategy");
  const actor = render("oop");
  expect(actor).toContain("0.25 combos");
  expect(actor).toContain("7.00");
  expect(actor).toContain("Strategy");
});

const profile: ProfileReport = {
  summary: {
    matched_nodes: 2, matched_hands: 8, iso_restricted: true,
    selectors: [{ kind: "lock", node: "x [?]", matched_nodes: 2, matched_hands: 8 }],
    resolved_nodes: [
      { node: 3, history: "xx[As]", kind: "lock", entry: 0, confidence: 0.5, partial: true },
      { node: 3, history: "xx[As]", kind: "frequency", entry: 0, confidence: null, partial: null },
      { node: 0, history: "", kind: "frozen", entry: null, confidence: null, partial: null },
    ],
  },
  frozen_nodes: [0], general_sum: true,
  frequencies: [{ entry: 0, node: 3, target: 0.5, achieved: null, error: null, lambda: 0.2 }],
};
const config = { lock: [{ node: "x [?]", hands: "AA", strategy: { check: 1 } }], frequency: [{ action: "check" }] };

describe("profile details", () => {
  it("shows exact resolved-node constraints and unavailable frequency metrics", () => {
    const html = renderToStaticMarkup(<ProfileDetails profile={profile} config={config} history="xx[As]" />).replaceAll("<!-- -->", "");
    expect(html).toContain("confidence 50.0%");
    expect(html).toContain("selected hands");
    expect(html).toContain("AA");
    expect(html).toContain("unavailable");
    expect(html).toContain("Frozen nodes: 1");
  });

  it("does not attribute a wildcard match to a different history", () => {
    const html = renderToStaticMarkup(<ProfileDetails profile={profile} config={config} history="xx[Ah]" />);
    expect(html).not.toContain("confidence 50.0%");
    expect(html).not.toContain("selected hands");
  });

  it("names an upstream freeze by its base run, never by the host path", () => {
    const freeze = { freeze_upstream: { solution: "/srv/runs/base/solution.sol", sha256: "654e23c7aea568155706a690" } };
    const linked = renderToStaticMarkup(<ProfileDetails profile={profile} config={freeze} history="" runIds={["base"]} />).replaceAll("<!-- -->", "");
    expect(linked).toContain('href="#/results/base"');
    expect(linked).toContain("654e23c7aea5");
    expect(linked).not.toContain("/srv/runs");
    const missing = renderToStaticMarkup(<ProfileDetails profile={profile} config={freeze} history="" />);
    expect(missing).not.toContain("href=");
    expect(missing).not.toContain("/srv/runs");
  });

  it("describes hand and category selections, strategies and targets without JSON", () => {
    const report: ProfileReport = {
      ...profile,
      summary: { ...profile.summary, resolved_nodes: [
        { node: 3, history: "xx[As]", kind: "lock", entry: 0, confidence: 0.8, partial: true },
        { node: 3, history: "xx[As]", kind: "incentive", entry: 0, confidence: null, partial: true },
        { node: 3, history: "xx[As]", kind: "frequency", entry: 0, confidence: null, partial: true },
      ] },
      frequencies: [{ entry: 0, node: 3, target: 0.5, achieved: 0.49, error: -0.01, lambda: 0.12345678 }],
    };
    const html = renderToStaticMarkup(<ProfileDetails profile={report} history="xx[As]" config={{
      lock: [{ hands: "AA,KK", strategy: { check: 0.5, "bet 3.3": 0.5 } }],
      incentive: [{ category: "toppair & !flushdraw", action: "bet 3.3", pot: 0.03 }],
      frequency: [{ hands: "AKs", action: "check", target: 0.5 }],
    }} />).replaceAll("<!-- -->", "");
    expect(html).toContain("hands AA,KK");
    expect(html).toContain("strategy check: 50.0%, bet 3.3: 50.0%");
    expect(html).toContain("confidence 80.0%");
    expect(html).toContain("category toppair &amp; !flushdraw");
    expect(html).toContain("action bet 3.3");
    expect(html).toContain("bonus 3.0% of pot");
    expect(html).toContain("hands AKs");
    expect(html).toContain("action check");
    expect(html).toContain("target 50.0%");
    expect(html).toContain("λ 0.1235");
    expect(html).not.toContain('{"');
  });

  it("describes per-combo strategies, all hands and BB incentives", () => {
    const report: ProfileReport = {
      ...profile,
      summary: { ...profile.summary, resolved_nodes: [
        { node: 3, history: "xx[As]", kind: "lock", entry: 0, confidence: 1, partial: true },
        { node: 3, history: "xx[As]", kind: "incentive", entry: 0, confidence: null, partial: false },
      ] },
    };
    const html = renderToStaticMarkup(<ProfileDetails profile={report} history="xx[As]" config={{
      lock: [{ combos: { AsKs: { call: 1 }, AhKh: { fold: 1 } } }],
      incentive: [{ action: "call", bb: 2 }],
    }} />).replaceAll("<!-- -->", "");
    expect(html).toContain("combos AsKs (call: 100.0%), AhKh (fold: 100.0%)");
    expect(html).toContain("all hands");
    expect(html).toContain("bonus 2 BB");
  });
});
