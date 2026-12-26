import { readFileSync } from "node:fs";
import { EditorState } from "@codemirror/state";
import { describe, expect, it } from "vitest";
import { valueSettingAt } from "./completion";
import { KEYWORDS, STREETS, VARIABLES } from "./vocabulary";

// The Rust dialect is the source of truth; the editor's copy must name the same words.
const read = (path: string) => readFileSync(new URL(`../../../../${path}`, import.meta.url), "utf8");

describe("vocabulary", () => {
  it("explains the three-player setting at its key, not its value or retired keys", () => {
    const doc = '[solver.values]\ntwo_way = "joint"\nthree_way = "solve"\n[solver.values.solve]\nflops = 128';
    const state = EditorState.create({ doc });
    expect(valueSettingAt(state, doc.indexOf("three_way"))?.text).toMatch(/"solve".*"checkdown"/);
    for (const token of ['"solve"', "two_way", "flops"]) {
      expect(valueSettingAt(state, doc.indexOf(token))).toBeNull();
    }
  });

  it("lists every shared tree condition with its kind and board flag", () => {
    const source = read("crates/nlh/src/script/context.rs").split("variables! {")[1]!;
    const rust = [...source.matchAll(/(common|history|board)\s*\{([^}]+)\}/g)].flatMap(([, group, body]) =>
      [...body!.matchAll(/\("(\w+)", (Bool|Number|Text)\)/g)].map(
        ([, name, kind]) => `${name}:${kind!.toLowerCase()}:${group === "board"}`,
      ),
    );
    expect(rust.length).toBeGreaterThan(0);
    expect(VARIABLES.map((v) => `${v.name}:${v.kind}:${v.board}`)).toEqual(rust);
  });

  it("lists every reserved word of crates/nlh/src/script/cond.rs and every street", () => {
    const source = read("crates/nlh/src/script/cond.rs");
    const list = /const KEYWORDS: &\[&str\] = &\[([\s\S]*?)\];/.exec(source)?.[1] ?? "";
    const rust = [...list.matchAll(/"([^"]+)"/g)].map(([, word]) => word!);
    expect(rust.length).toBeGreaterThan(0);
    expect([...KEYWORDS].sort()).toEqual([...rust, ...STREETS].sort());
  });
});
