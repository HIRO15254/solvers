import { Card, Checkbox } from "../cryst";
import { getAt } from "../lib/config";
import { DocSelect, DocText, FieldIssue, useDoc } from "./DocFields";

const LEAF_FIELDS = [
  ["boards", "Training boards", "32"],
  ["eval_boards", "Evaluation boards (even)", "1024"],
  ["buckets", "Buckets", "16"],
  ["levels", "Levels", "4"],
  ["low_spr_levels", "Low SPR levels", "2.5:2"],
  ["prior", "Prior (combos)", "10"],
  ["opponent_levels", "Opponent equity streets", "flop,turn,river"],
  ["hand", "Hand groups", "draws,pairs"],
  ["first_pass_iterations", "First pass iterations", "1000"],
] as const;

const THREE_WAY_FIELDS = [
  ["flops", "Shared flops", "128"],
  ["training_deals", "Training deals", "2000000"],
  ["value_deals", "Value deals", "4000"],
  ["refresh_every", "Refresh every", "100"],
  ["refresh_until", "Refresh until", "1000"],
  ["seed", "Seed", "0"],
] as const;

export const PREFLOP_FIXED_VALUE_KEYS = ["solver.values.two_way", "solver.values.four_plus"];

export const PREFLOP_KEYS = [
  "solver.bunching",
  ...[...LEAF_FIELDS.map(([key]) => key), "leaf_groups", "flop_groups", "reach"].map((key) => `solver.leaves.${key}`),
  "solver.values.three_way",
  ...THREE_WAY_FIELDS.map(([key]) => `solver.values.solve.${key}`),
  "output.probability_encoding",
  "output.action_ev",
];

export function PreflopSolver() {
  const { doc, update } = useDoc();
  return (
    <>
      <Card title="Preflop model" description="169 classes. Postflop is approximated; the stopping metric is not a guarantee of strategy quality.">
        <Checkbox label="Account for folded cards (bunching)" checked={getAt(doc, ["solver", "bunching"]) !== false}
          onCheckedChange={(checked) => update(["solver", "bunching"], checked ? undefined : false)} />
        <FieldIssue keys={["solver.bunching"]} />
      </Card>
      <Card title="Heads-up flops" description="Trained jointly. With own groups, a first pass builds a profile before the final pass when there are Postflop decisions.">
        <div className="form-grid">
          <DocSelect label="Leaf groups" path={["solver", "leaves", "leaf_groups"]} options={["own", "none"]} defaultLabel="Default (own)" />
          <DocSelect label="Reach" path={["solver", "leaves", "reach"]} options={["current", "average"]} defaultLabel="Default (current)" />
          <DocSelect label="Flop groups" path={["solver", "leaves", "flop_groups"]} options={["recommended", "recommended:flop", "none"]} defaultLabel="Default (recommended)" />
          {LEAF_FIELDS.map(([key, label, placeholder]) => (
            <DocText key={key} label={label} path={["solver", "leaves", key]} placeholder={placeholder} />
          ))}
        </div>
      </Card>
      <Card title="Multiway flops" description="Three-way solve settings apply only in the final pass. Four or more players always check down.">
        <div className="form-grid">
          <DocSelect label="Three players" path={["solver", "values", "three_way"]} options={["solve", "checkdown"]} defaultLabel="Default (solve)" />
          {getAt(doc, ["solver", "values", "three_way"]) !== "checkdown" && THREE_WAY_FIELDS.map(([key, label, placeholder]) => (
            <DocText key={key} label={label} path={["solver", "values", "solve", key]} placeholder={placeholder} />
          ))}
        </div>
        <FieldIssue keys={PREFLOP_FIXED_VALUE_KEYS} />
      </Card>
    </>
  );
}
