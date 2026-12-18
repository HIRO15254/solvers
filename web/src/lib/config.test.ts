import { afterEach, describe, expect, it, vi } from "vitest";
import { getAt, readDoc, readSetupDoc, restoreSetupDraft, setAt, setupKind, TEMPLATES, writeDoc } from "./config";

describe("Setup documents", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("recovers a usable template when an older draft has malformed tournament payouts", () => {
    vi.stubGlobal("localStorage", { getItem: () => 'schema = "solvers.nlh/v1"\n[economics]\nkind = "tournament"\npayouts = "10,5"' });
    const { doc, error } = restoreSetupDraft();
    expect(error).toMatch(/payouts/i);
    expect(setupKind(doc)).toBe("hu-postflop");
    expect(getAt(doc, ["spot", "board"])).toBeTruthy();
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
