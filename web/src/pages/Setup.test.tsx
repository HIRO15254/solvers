import { expect, it, vi } from "vitest";
import { parseIssue } from "../components/DocFields";
import { issueStep } from "./Setup";

// The browser-only controls are not rendered by this routing test.
vi.mock("../cryst", () => ({}));

it.each([
  ["mw-preflop", "solver.leaves.levels", "must be a multiple of 2"],
  ["mw-preflop", "run.final_checkpoint", "expected a boolean"],
  ["hu-postflop", "run.final_checkpoint", "expected a boolean"],
] as const)("routes a %s issue for %s to its Solver field", (kind, path, message) => {
  const issue = parseIssue(`NLH003: ${path}: ${message}`);
  expect(issue).not.toBeNull();
  expect(issueStep(issue!, kind)).toEqual({ step: "solver", onField: true });
});

it("routes removed settings to the TOML editor", () => {
  const issue = parseIssue("NLH002: solver.values.solve: removed in 1.0.0");
  expect(issue).not.toBeNull();
  expect(issueStep(issue!, "mw-preflop")).toEqual({ step: "toml", onField: false });
});
