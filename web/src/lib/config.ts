// The Setup form edits a `solvers.nlh/v1` document as a TOML value tree.
// Keys the form has no field for are kept as they are, so opening a config
// and solving it never drops part of it; defaults and validation belong to
// `solvers validate` through the daemon (docs/app-architecture.md R4).

import { parse, stringify, type TomlPrimitive, type TomlTable } from "smol-toml";
import type { GameKind } from "../api/types";

export type Doc = TomlTable;
export type Path = readonly string[];

export const SCHEMA = "solvers.nlh/v1";

export function readDoc(text: string): Doc {
  return parse(text);
}

/** A string TOML can hold as a multi-line literal: no `'''`, no trailing `'`, no control character but tab and LF. */
const MULTILINE_LITERAL = /^(?![\s\S]*''')(?![\s\S]*'$)[^\x00-\x08\x0b-\x1f\x7f]*$/;

/**
 * TOML text for `doc`. smol-toml writes every string on one quoted line; a
 * string with line breaks (a tree script) goes out as a placeholder instead
 * and comes back as a `'''` literal, the way the examples write scripts.
 */
export function writeDoc(doc: Doc): string {
  const { schema, ...rest } = doc;
  const literals: string[] = [];
  let mark = "SOLVERSLITERAL";
  while (JSON.stringify(doc).includes(mark)) mark += "X";
  const swap = (value: unknown): unknown => {
    if (typeof value === "string") {
      const normalized = value.replace(/\r\n/g, "\n");
      if (!normalized.includes("\n") || !MULTILINE_LITERAL.test(normalized)) return value;
      literals.push(normalized);
      return `${mark}${literals.length - 1}N`;
    }
    if (Array.isArray(value)) return value.map(swap);
    if (typeof value !== "object" || value === null || value instanceof Date) return value;
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, swap(item)]));
  };
  const text = stringify(swap({ schema: schema ?? SCHEMA, ...rest }) as Doc);
  return literals.reduce((out, literal, i) => out.replace(`"${mark}${i}N"`, () => `'''\n${literal}'''`), text);
}

export function getAt(doc: Doc, path: Path): unknown {
  let node: unknown = doc;
  for (const key of path) {
    if (typeof node !== "object" || node === null || Array.isArray(node)) return undefined;
    node = (node as TomlTable)[key];
  }
  return node;
}

/**
 * Returns a copy of `doc` with `path` set to `value`. `undefined` removes the
 * key, and tables left empty by the removal go with it, so clearing a field
 * falls back to the default instead of writing an empty table.
 */
export function setAt(doc: Doc, path: Path, value: TomlPrimitive | undefined): Doc {
  const [key, ...rest] = path;
  if (key === undefined) return doc;
  const copy: Doc = { ...doc };
  if (rest.length === 0) {
    if (value === undefined) delete copy[key];
    else copy[key] = value;
    return copy;
  }
  const child = copy[key];
  const table = typeof child === "object" && child !== null && !Array.isArray(child) ? (child as Doc) : {};
  const next = setAt(table, rest, value);
  if (Object.keys(next).length === 0) delete copy[key];
  else copy[key] = next;
  return copy;
}

/**
 * Reads a form field: empty is "not written", a decimal number is a number,
 * anything else stays text for the validator to judge.
 */
export function fieldValue(text: string): string | number | undefined {
  const trimmed = text.trim();
  if (trimmed === "") return undefined;
  return /^-?\d+(\.\d+)?$/.test(trimmed) ? Number(trimmed) : trimmed;
}

/** Reads a comma-separated list field (`100, 60, 0`). */
export function listValue(text: string): (string | number)[] | undefined {
  const items = text
    .split(",")
    .map((item) => fieldValue(item))
    .filter((item) => item !== undefined);
  return items.length === 0 ? undefined : items;
}

export function fieldText(value: unknown): string {
  if (value === undefined || value === null) return "";
  if (Array.isArray(value)) return value.map(fieldText).join(", ");
  return String(value);
}

/** A line without a board is an unfinished Postflop spot, not a Preflop root. */
export function setupKind(doc: Doc): GameKind {
  return getAt(doc, ["spot", "board"]) !== undefined || fieldText(getAt(doc, ["spot", "line"])).trim()
    ? "hu-postflop" : "mw-preflop";
}

export const DRAFT_KEY = "solvers.setup.draft";

/** Protect the editor's typed controls. Domain and resource checks stay in the daemon. */
export function readSetupDoc(text: string): Doc {
  const doc = readDoc(text);
  if (doc.schema !== SCHEMA) throw new Error(`Expected schema = "${SCHEMA}".`);
  const payouts = getAt(doc, ["economics", "payouts"]);
  if (payouts !== undefined && (!Array.isArray(payouts) || !payouts.every(Number.isFinite))) {
    throw new Error("economics.payouts must be an array of numbers.");
  }
  for (const key of ["table", "spot", "ranges", "profile", "economics", "solver", "output", "run", "meta", "tree"]) {
    const part = doc[key];
    if (part !== undefined && (typeof part !== "object" || Array.isArray(part) || part instanceof Date)) {
      throw new Error(`Expected [${key}] to be a table.`);
    }
  }
  return doc;
}

type FixedValue = string | number | boolean;
type RetiredSetting = readonly [Path, FixedValue | Readonly<Record<string, FixedValue>>];

// These are the fixed values in docs/plans/v1-settings.jp.md. Whole retired
// tables can be dropped only if all their explicitly stored values are fixed.
const POSTFLOP_RETIRED = [
  [["solver", "iso_merging"], true],
  [["solver", "cfr_precision"], "f32"],
  [["solver", "parallel"], { chance_depth: 2, min_children: 12 }],
] as const satisfies readonly RetiredSetting[];

const PREFLOP_RETIRED = [
  [["solver", "kind"], "trunk"],
  [["solver", "leaves", "low_spr_levels"], "2.5:2"],
  [["solver", "leaves", "prior"], 10],
  [["solver", "leaves", "reach"], "current"],
  [["solver", "leaves", "opponent_levels"], "flop,turn,river"],
  [["solver", "leaves", "flop_groups"], "recommended"],
  [["solver", "leaves", "hand"], "draws,pairs"],
  [["solver", "leaves", "leaf_groups"], "own"],
  [["solver", "values", "two_way"], "joint"],
  [["solver", "values", "four_plus"], "checkdown"],
  [["solver", "values", "solve"], {
    flops: 128, training_deals: 2_000_000, value_deals: 4000,
    refresh_every: 100, refresh_until: 1000, seed: 0,
  }],
  [["output", "probability_encoding"], "u16"],
] as const satisfies readonly RetiredSetting[];

function omitRetiredSetting(doc: Doc, [path, fixed]: RetiredSetting): Doc {
  const value = getAt(doc, path);
  const same = typeof fixed === "object"
    ? typeof value === "object" && value !== null && !Array.isArray(value) && !(value instanceof Date) &&
      Object.entries(value).every(([key, item]) => Object.hasOwn(fixed, key) && fixed[key] === item)
    : value === fixed;
  return same ? setAt(doc, path, undefined) : doc;
}

/** Read a saved run as a new solve, leaving non-default retired settings for validation. */
export function readRunSetupDoc(text: string): Doc {
  const doc = readSetupDoc(text);
  if (setupKind(doc) === "mw-preflop") return PREFLOP_RETIRED.reduce<Doc>(omitRetiredSetting, doc);
  return omitRetiredSetting(POSTFLOP_RETIRED.reduce<Doc>(omitRetiredSetting, doc), [
    ["solver", "algorithm"],
    { schedule: "dcfr", alpha: 1.25, beta: 0.5, gamma: 4, pow4_reset: getAt(doc, ["solver", "storage"]) === "i16" },
  ]);
}

/** Both products' self-contained examples, bundled at build time. */
const EXAMPLES = import.meta.glob("../../../examples/{hu-postflop,mw-preflop}/*.toml", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

export interface Template {
  name: string;
  gameKind: GameKind;
  text: string;
}

/** A corrupt legacy draft must not prevent Setup or the recovery controls from mounting. */
export function restoreSetupDraft(): { doc: Doc; error?: string } {
  let error: string | undefined;
  try {
    const saved = localStorage.getItem(DRAFT_KEY);
    // A draft can contain user edits; it is not a saved run.
    if (saved) return { doc: readSetupDoc(saved) };
  } catch (e) {
    error = (e as Error).message;
  }
  const template = TEMPLATES.find((entry) => entry.gameKind === "hu-postflop" && entry.name === "flop_srp")!;
  return { doc: setAt(readSetupDoc(template.text), ["meta", "name"], undefined), error };
}

/** Listed before the small examples. */
const FULL_EXAMPLES = ["flop_srp", "6max_100bb_cash"];

// External tree files cannot be carried in a self-contained daemon config.
export const TEMPLATES: Template[] = Object.entries(EXAMPLES)
  .map(([path, text]): Template => ({
    name: path.replace(/^.*\/(.*)\.toml$/, "$1"),
    gameKind: path.includes("/mw-preflop/") ? "mw-preflop" : "hu-postflop",
    text,
  }))
  .filter((template) => !/^\s*source\s*=/m.test(template.text))
  .sort((a, b) => Number(FULL_EXAMPLES.includes(b.name)) - Number(FULL_EXAMPLES.includes(a.name)) || a.name.localeCompare(b.name));
