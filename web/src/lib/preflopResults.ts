import { api } from "../api/client";
import type { MwActionRow, MwRangeRow, MwStrategyRow, MwTreeRow, MwValueRow } from "../api/types";

export interface PreflopNode {
  row: MwTreeRow;
  frequencies: Map<string, number | null>;
  strategy: Map<string, MwStrategyRow>;
  ranges: Map<string, Map<string, MwRangeRow>>;
  values: Map<string, MwValueRow>;
}

/** A boundary has ranges but no decision. A decision may have no stored classes. */
export async function loadPreflopNode(id: string, history: string, actionEv: boolean): Promise<PreflopNode> {
  const selector = [history || "root"];
  const [row] = await api.solution<MwTreeRow[]>(id, "tree", selector);
  if (!row) throw new Error(`No saved node at ${selector[0]}.`);
  const decision = row.kind === "action";
  const [actions, strategy, reach] = await Promise.all([
    decision ? api.solution<MwActionRow[]>(id, "actions", selector) : [],
    decision && row.stored ? api.solution<MwStrategyRow[]>(id, "strategy", selector) : [],
    decision && actionEv ? api.solution<MwValueRow[]>(id, "ev", selector) : api.solution<MwRangeRow[]>(id, "range", selector),
  ]);
  // Older daemons returned combo rows. Do not mistake an incompatible export for 169 unknowns.
  if ((reach.length && !reach[0]?.class) || (strategy.length && !strategy[0]?.class)) {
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
