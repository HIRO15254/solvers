import { type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { MwSolSummary } from "../api/types";
import { api } from "../api/client";
import { loadPreflopNode, type PreflopNode } from "../lib/preflopResults";
import { PreflopMatrix } from "./PreflopResults";

vi.mock("../cryst", () => {
  const container = ({ children }: { children?: ReactNode }) => <div>{children}</div>;
  return { Card: container, CardContent: container };
});

afterEach(() => vi.unstubAllGlobals());

const summary: MwSolSummary = {
  iterations: 8, wall_secs: 1, pot: 1.5, nodes: 3, stored_nodes: 1, utility_unit: "BB", action_ev: true,
  seats: [], trunk: { pass1_iterations: 0, evaluation: null },
};
const tree = {
  history: "", kind: "action", actor: "BTN", actions: ["fold", "raise to 2"], children: ["f", "r2"],
  child_kinds: ["terminal", "action"], stored: true, pot: 1.5, street: "preflop",
};
const exportsByView = {
  strategy: [{ actor: "BTN", class: "AA", weight: 0, probabilities: [0, 1] }],
  actions: [{ action: "fold", frequency: 0 }, { action: "raise to 2", frequency: null }],
  ev: [
    { seat: "BTN", class: "AA", weight: 0, ev: 0, action_ev: [0, 2.5] },
    { seat: "BTN", class: "KK", weight: null, ev: null, action_ev: [] },
    { seat: "BB", class: "AA", weight: 0.25, ev: null, action_ev: [] },
  ],
  range: [{ seat: "BB", class: "AA", weight: 0.25 }],
};

function serve(views: Record<string, unknown>) {
  const urls: URL[] = [];
  vi.stubGlobal("localStorage", { getItem: () => null });
  vi.stubGlobal("fetch", async (input: string) => {
    const url = new URL(input, "http://localhost");
    urls.push(url);
    const view = url.pathname.split("/").at(-1)!;
    if (!(view in views)) throw new Error(`Unexpected ${view}`);
    return { ok: true, json: async () => views[view] };
  });
  return urls;
}

function render(node: PreflopNode, selected: string, seat = "BTN", actionEv = true) {
  return renderToStaticMarkup(<PreflopMatrix node={node} selected={selected} onSelect={() => {}}
    summary={{ ...summary, action_ev: actionEv }} tab={seat === "BTN" ? "strategy" : "range"} seat={seat} />)
    .replaceAll("<!-- -->", "");
}

describe("Preflop exports", () => {
  it("distinguishes unvisited classes and unknown frequencies from actual zeros", async () => {
    const urls = serve({ ...exportsByView, tree: [tree] });
    const node = await loadPreflopNode("test", "", true);
    expect(node.frequencies.get("fold")).toBe(0);
    expect(node.frequencies.get("raise to 2")).toBeNull();
    expect(render(node, "AA")).toContain("0.0%");
    expect(render(node, "AA")).toContain("Zero reach");
    expect(render(node, "AA")).toContain("EV 0");
    expect(render(node, "AA")).toContain("EV 2.5");
    const unknown = render(node, "KK");
    expect(unknown).toContain("No strategy stored for this class");
    expect(unknown).toContain("EV ?");
    expect(unknown).not.toContain("EV 0");
    const other = render(node, "AA", "BB");
    expect(other).toContain("25.0%");
    expect(other).not.toContain("EV 2.5");
    expect(other).not.toContain("raise to 2");
    for (const url of urls) {
      expect(url.searchParams.get("node")).toBe("root");
      expect(url.searchParams.has("resolve")).toBe(false);
      expect(url.searchParams.has("restOfStreet")).toBe(false);
    }
  });

  it("rejects old combo exports instead of showing all-unknown strategies", async () => {
    serve({ ...exportsByView, tree: [tree], strategy: [{ combo: "AA", actor: "BTN", probabilities: [0, 1] }] });
    await expect(loadPreflopNode("test", "", true)).rejects.toThrow("lacks hand classes");
  });

  it("uses range without action EV, including at unstored and terminal nodes", async () => {
    for (const kind of ["action", "terminal"]) {
      const urls = serve({ tree: [{ ...tree, history: "f", kind, stored: false, actor: kind === "action" ? "BB" : null }],
        range: exportsByView.range, ...(kind === "action" ? { actions: [] } : {}) });
      const node = await loadPreflopNode("test", "f", false);
      expect(render(node, "AA", "BB", false)).toContain("25.0%");
      expect(render(node, "AA", "BB", false)).not.toContain("Class EV");
      expect(urls.every((url) => url.searchParams.get("node") === "f")).toBe(true);
    }
  });
});

it("continues at the daemon's byte cursor, not the number of progress rows", async () => {
  const urls = serve({ progress: { rows: [{ iteration: 1 }], nextOffset: 123, terminal: false } });
  const page = await api.progress("a b", 0);
  await api.progress("a b", page.nextOffset);
  expect(urls[1]?.pathname).toBe("/v1/runs/a%20b/progress");
  expect(urls[1]?.searchParams.get("from")).toBe("123");
});
