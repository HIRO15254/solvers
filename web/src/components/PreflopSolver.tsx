import { Card, Checkbox } from "../cryst";
import { getAt } from "../lib/config";
import { DocSelect, DocText, FieldIssue, useDoc } from "./DocFields";

const LEAF_FIELDS = [
  ["boards", "Training boards", "32"],
  ["eval_boards", "Evaluation boards (even)", "1024"],
  ["buckets", "Buckets", "16"],
  ["levels", "Levels", "4"],
  ["first_pass_iterations", "First pass iterations", "1000"],
] as const;

export const PREFLOP_KEYS = [
  "solver.bunching",
  ...LEAF_FIELDS.map(([key]) => `solver.leaves.${key}`),
  "solver.values.three_way",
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
      <Card title="Heads-up flops" description="Trained jointly with Preflop. When there are Postflop decisions, a first pass builds a profile for the final pass.">
        <div className="form-grid">
          {LEAF_FIELDS.map(([key, label, placeholder]) => (
            <DocText key={key} label={label} path={["solver", "leaves", key]} placeholder={placeholder}
              hint={key === "levels" ? "Must be a multiple of 2." : undefined} />
          ))}
        </div>
      </Card>
      <Card title="Multiway flops" description="Three-way flops are solved only in the final pass. Four or more players always check down.">
        <div className="form-grid">
          <DocSelect label="Three players" path={["solver", "values", "three_way"]} options={["solve", "checkdown"]} defaultLabel="Default (solve)" />
        </div>
      </Card>
    </>
  );
}
