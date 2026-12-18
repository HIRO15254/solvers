import { expect, it, vi } from "vitest";
import { parseIssue } from "../components/DocFields";
import { issueStep } from "./Setup";

// The browser-only controls are not rendered by this routing test.
vi.mock("../cryst", () => ({}));

it.each([
  ["solver.values.two_way", "flop provider must be Joint"],
  ["solver.values.four_plus", "flop provider must be Checkdown"],
])("routes a Preflop validation issue for %s to the Solver card", (path, message) => {
  const issue = parseIssue(`NLH003: ${path}: ${message}`);
  expect(issue).not.toBeNull();
  expect(issueStep(issue!, "mw-preflop")).toEqual({ step: "solver", onField: true });
});
