import { afterEach, describe, expect, it, vi } from "vitest";
import { getAt, readDoc, readRunSetupDoc, readSetupDoc, restoreSetupDraft, setAt, setupKind, TEMPLATES, writeDoc } from "./config";

describe("Setup documents", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("recovers a usable template when an older draft has malformed tournament payouts", () => {
    vi.stubGlobal("localStorage", { getItem: () => 'schema = "solvers.nlh/v1"\n[economics]\nkind = "tournament"\npayouts = "10,5"' });
    const { doc, error } = restoreSetupDraft();
    expect(error).toMatch(/payouts/i);
    expect(setupKind(doc)).toBe("hu-postflop");
    expect(getAt(doc, ["spot", "board"])).toBeTruthy();
  });

  it("only strips fixed retired settings when opening a saved Preflop run", () => {
    const text = `schema = "solvers.nlh/v1"
[solver]
kind = "trunk"
bunching = "ordered"
[solver.leaves]
low_spr_levels = "2.5:2"
prior = 10.0
reach = "current"
opponent_levels = "flop,turn,river"
flop_groups = "recommended"
hand = "draws,pairs"
leaf_groups = "none"
levels = 8
[solver.values]
two_way = "joint"
three_way = "checkdown"
four_plus = "checkdown"
[solver.values.solve]
flops = 128
training_deals = 2000000
value_deals = 4000
refresh_every = 100
refresh_until = 1000
seed = 0
[output]
probability_encoding = "u16"
[run]
final_checkpoint = false`;
    expect(readRunSetupDoc(text)).toEqual({
      schema: "solvers.nlh/v1",
      solver: { bunching: "ordered", leaves: { leaf_groups: "none", levels: 8 }, values: { three_way: "checkdown" } },
      run: { final_checkpoint: false },
    });
    vi.stubGlobal("localStorage", { getItem: () => text });
    expect(restoreSetupDraft().doc).toEqual(readDoc(text));
    expect(getAt(readSetupDoc(text), ["solver", "kind"])).toBe("trunk");
  });

  it.each([
    ["i16", true, true],
    ["auto", false, true],
    ["i16", false, false],
    ["f32", true, false],
  ] as const)("accounts for storage %s when importing a Postflop run with reset %s", (storage, reset, fixed) => {
    const text = `schema = "solvers.nlh/v1"
[spot]
board = "As Ks Qs"
[solver]
storage = "${storage}"
iso_merging = true
cfr_precision = "f64"
[solver.algorithm]
schedule = "dcfr"
alpha = 1.25
beta = 0.5
gamma = 4.0
pow4_reset = ${reset}
[solver.parallel]
chance_depth = 2
min_children = 12`;
    expect(readRunSetupDoc(text).solver).toEqual({
      storage,
      cfr_precision: "f64",
      ...(!fixed && { algorithm: { schedule: "dcfr", alpha: 1.25, beta: 0.5, gamma: 4, pow4_reset: reset } }),
    });
  });

  it.each(["hu-postflop", "mw-preflop"] as const)("retains product and edits through save and reopen: %s", (kind) => {
    const template = TEMPLATES.find((example) => example.gameKind === kind)!;
    const original = readSetupDoc(template.text);
    const edited = setAt(original, ["ranges", "BB"], "AA,AKs");
    const reopened = readSetupDoc(writeDoc(edited));
    expect(setupKind(reopened)).toBe(kind);
    expect(getAt(reopened, ["ranges", "BB"])).toBe("AA,AKs");
    expect(getAt(reopened, ["tree", "script"])).toEqual(getAt(original, ["tree", "script"]));
    if (kind === "mw-preflop") expect(reopened.spot).toBeUndefined();
  });

  it.each(["[", 'schema = "obsolete"', 'schema = "solvers.nlh/v1"\ntable = 3',
    'schema = "solvers.nlh/v1"\n[economics]\npayouts = ["oops"]'])("rejects unsafe saved drafts: %s", (text) => {
    expect(() => readSetupDoc(text)).toThrow();
  });
});

describe("writeDoc", () => {
  it("writes a multi-line script as a literal and reads it back unchanged", () => {
    const script = 'flop {\n  when donk { remove bet }\n  replace bet [33, "x"]\n}\n';
    const text = writeDoc({ tree: { script } });
    expect(text).toContain("script = '''\nflop {\n");
    expect(readDoc(text)).toEqual({ schema: "solvers.nlh/v1", tree: { script } });
  });

  it("writes CRLF scripts as LF multi-line literals", () => {
    const text = writeDoc({ tree: { script: "flop {\r\n  replace bet [33%]\r\n}\r\n" } });
    expect(text).toContain("script = '''\nflop {\n");
    expect(readDoc(text).tree).toEqual({ script: "flop {\n  replace bet [33%]\n}\n" });
  });

  it("keeps strings a literal cannot hold as quoted strings", () => {
    for (const value of ["a\n'''b", "a\nb'", "SOLVERSLITERAL0N\nb"]) {
      const text = writeDoc({ meta: { name: value }, tree: { script: "x\ny" } });
      expect(readDoc(text)).toEqual({ schema: "solvers.nlh/v1", meta: { name: value }, tree: { script: "x\ny" } });
    }
  });
});
