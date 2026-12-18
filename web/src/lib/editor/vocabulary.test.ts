import { readFileSync } from "node:fs";
import { EditorState } from "@codemirror/state";
import { describe, expect, it } from "vitest";
import { valueSettingAt } from "./completion";
import { KEYWORDS, STREETS, VALUE_SETTING_DOCS, VARIABLES } from "./vocabulary";

// The Rust dialect is the source of truth; the editor's copy must name the same words.
const read = (path: string) => readFileSync(new URL(`../../../../${path}`, import.meta.url), "utf8");

describe("vocabulary", () => {
  it("explains each trunk value setting from the P2 template, at the key only", () => {
    const template = read("crates/cli/src/config_new.rs").split('const P2_MINIMAL: &str = r#"')[1]!.split('"#;')[0]!;
    const state = EditorState.create({ doc: template });
    const keyPaths: string[] = [];
    for (let n = 1; n <= state.doc.lines; n++) {
      const line = state.doc.line(n);
      if (!/^\w+\s*=/.test(line.text)) continue;
      const setting = valueSettingAt(state, line.from);
      if (setting) keyPaths.push(setting.word);
      expect(valueSettingAt(state, line.from + line.text.indexOf("=") + 1)).toBeNull();
    }
    expect(keyPaths.sort()).toEqual(Object.keys(VALUE_SETTING_DOCS).sort());
    expect(valueSettingAt(state, template.indexOf("three_way"))?.text).toMatch(/"solve".*"checkdown"/);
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
