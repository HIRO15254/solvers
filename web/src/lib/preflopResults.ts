import { api } from "../api/client";
import type { MwDecisionRows, MwRangeRow, MwStrategyRow, MwTreeRow, MwValueRow } from "../api/types";

export interface PreflopNode {
  row: MwTreeRow;
  frequencies: Map<string, number | null>;
  strategy: Map<string, MwStrategyRow>;
  ranges: Map<string, Map<string, MwRangeRow>>;
  values: Map<string, MwValueRow>;
}

/** A boundary has ranges but no decision. A decision may have no stored classes. */
export async function loadPreflopNode(id: string, history: string): Promise<PreflopNode> {
  const selector = [history || "root"];
  const { tree: [row], actions, strategy, ev, range } = await api.solution<MwDecisionRows>(id, "decision", selector);
  if (!row) throw new Error(`No saved node at ${selector[0]}.`);
  const reach = ev.length ? ev : range;
  // Older daemons returned combo rows. Do not mistake an incompatible export for 169 unknowns.
  if ((range.length && !range[0]?.class) || (ev.length && !ev[0]?.class) || (strategy.length && !strategy[0]?.class)) {
    throw new Error("Preflop export lacks hand classes. Update the solver and daemon together with the GUI.");
  }
  const ranges = new Map<string, Map<string, MwRangeRow>>();
  const values = new Map<string, MwValueRow>();
  for (const hand of reach) {
    let seat = ranges.get(hand.seat);
    if (!seat) ranges.set(hand.seat, seat = new Map());
    seat.set(hand.class, hand);
    if (hand.seat === row.actor && "action_ev" in hand) values.set(hand.class, hand as MwValueRow);
  }
  return {
    row, values, ranges,
    frequencies: new Map(actions.map((action) => [action.action, action.frequency])),
    strategy: new Map(strategy.map((hand) => [hand.class, hand])),
  };
}
