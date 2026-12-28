import { createElement, isValidElement, type ReactNode } from "react";
import type * as ReactModule from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RunSummary } from "../api/types";
import { ResultsButton, RunsPage } from "./Runs";

// Run the page's hooks in Node without mounting browser-only controls.
const host = vi.hoisted(() => ({
  slots: [] as unknown[],
  index: 0,
  deps: undefined as unknown[] | undefined,
  effect: undefined as (() => () => void) | undefined,
  runs: vi.fn<() => Promise<RunSummary[]>>(),
}));

vi.mock("react", async (original) => {
  const react = await original<typeof ReactModule>();
  return {
    ...react,
    useCallback: <T,>(callback: T) => {
      const index = host.index++;
      return host.slots[index] ??= callback;
    },
    useEffect: (effect: () => () => void, deps: unknown[]) => {
      if (!host.deps || !deps.every((value, index) => Object.is(value, host.deps![index]))) {
        host.deps = deps;
        host.effect = effect;
      }
    },
    useMemo: (make: () => unknown) => make(),
    useRef: (initial: unknown) => {
      const index = host.index++;
      return host.slots[index] ??= { current: initial };
    },
    useState: (initial: unknown) => {
      const index = host.index++;
      if (!(index in host.slots)) host.slots[index] = initial;
      return [host.slots[index], (value: unknown) => {
        host.slots[index] = typeof value === "function" ? value(host.slots[index]) : value;
      }];
    },
  };
});
vi.mock("../api/client", () => ({ api: { runs: host.runs } }));

vi.mock("../cryst", () => {
  const container = ({ children }: { children?: ReactNode }) => createElement("div", null, children);
  return {
    Card: container, CardContent: container, Button: container, EmptyState: container,
    Icon: container, Select: container, Tabs: container, Alert: container, Badge: container,
    Input: container, Label: container, Popover: container, PopoverContent: container, PopoverTrigger: container,
    Table: container, TableBody: container, TableCell: container, TableHead: container,
    TableHeader: container, TableRow: container,
  };
});

describe("Runs list polling", () => {
  let unmount: (() => void) | undefined;

  afterEach(() => {
    unmount?.();
    unmount = undefined;
    host.slots = [];
    host.deps = undefined;
    vi.unstubAllGlobals();
    vi.useRealTimers();
    host.runs.mockReset();
  });

  function render() {
    host.index = 0;
    const page = RunsPage({});
    if (host.effect) {
      unmount?.();
      unmount = host.effect();
      host.effect = undefined;
    }
    return page;
  }

  function mount(read: () => RunSummary[]) {
    vi.useFakeTimers();
    vi.stubGlobal("window", Object.assign(new EventTarget(), { setTimeout }));
    host.runs.mockImplementation(async () => read());
    return render();
  }

  function clickRefresh(node: ReactNode) {
    function find(node: ReactNode): (() => void) | undefined {
      if (Array.isArray(node)) {
        for (const child of node) {
          const click = find(child);
          if (click) return click;
        }
      }
      if (!isValidElement<{ children?: ReactNode; onClick?: () => void }>(node)) return;
      return node.props.children === "Refresh" ? node.props.onClick : find(node.props.children);
    }
    find(node)!();
  }

  it("requests the idle list only twice in 29 seconds, including the initial request", async () => {
    mount(() => []);
    await vi.advanceTimersByTimeAsync(29_000);
    expect(host.runs).toHaveBeenCalledTimes(2);
  });

  it("refreshes immediately on focus and explicit refresh, then restarts the idle interval", async () => {
    mount(() => []);
    await vi.advanceTimersByTimeAsync(10_000);
    window.dispatchEvent(new Event("focus"));
    const page = render();
    expect(host.runs).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(1_000);
    clickRefresh(page);
    render();
    expect(host.runs).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(14_999);
    expect(host.runs).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(1);
    expect(host.runs).toHaveBeenCalledTimes(4);
  });

  it("discovers an external run on the idle poll and polls fast until it finishes", async () => {
    const run = {
      runId: "external", state: "queued", gameKind: "mw-preflop",
      configHash: "x", createdUnixMs: 0, eventsOffset: 0, resumable: false,
    } satisfies RunSummary;
    let list: RunSummary[] = [];
    mount(() => [...list]);
    await vi.advanceTimersByTimeAsync(1);
    list = [run];
    await vi.advanceTimersByTimeAsync(14_999);
    expect(host.runs).toHaveBeenCalledTimes(2);

    list = [{ ...run, state: "running" }];
    await vi.advanceTimersByTimeAsync(2_000);
    expect(host.runs).toHaveBeenCalledTimes(3);

    list = [{ ...run, state: "completed" }];
    await vi.advanceTimersByTimeAsync(2_000);
    expect(host.runs).toHaveBeenCalledTimes(4);
    await vi.advanceTimersByTimeAsync(14_999);
    expect(host.runs).toHaveBeenCalledTimes(4);
    await vi.advanceTimersByTimeAsync(1);
    expect(host.runs).toHaveBeenCalledTimes(5);
  });
});

describe("run Results button", () => {
  it("only offers Results for terminal runs with a solution, including failed or stopped Preflop runs", () => {
    const run = { runId: "resume", state: "completed", gameKind: "hu-postflop", configHash: "x", createdUnixMs: 0, eventsOffset: 0, resumable: true } satisfies RunSummary;
    expect(renderToStaticMarkup(<ResultsButton run={run} hasSolution />)).toContain("Results");
    expect(renderToStaticMarkup(<ResultsButton run={{ ...run, state: "running" }} hasSolution />)).toBe("");
    expect(renderToStaticMarkup(<ResultsButton run={{ ...run, state: "queued" }} hasSolution />)).toBe("");
    expect(renderToStaticMarkup(<ResultsButton run={run} hasSolution={false} />)).toBe("");
    for (const state of ["completed", "canceled", "failed", "interrupted"] as const) {
      const stopped = { ...run, gameKind: "mw-preflop", state } as const;
      expect(renderToStaticMarkup(<ResultsButton run={stopped} hasSolution />)).toContain("Results");
      expect(renderToStaticMarkup(<ResultsButton run={stopped} hasSolution={false} />)).toBe("");
    }
  });
});
