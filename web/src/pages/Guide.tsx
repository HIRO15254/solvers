import { Icon } from "../cryst";

interface Section {
  id: string;
  title: string;
  /** A screenshot under `public/guide/`, taken from this GUI. */
  image?: string;
  alt?: string;
  steps: string[];
}

const SECTIONS: Section[] = [
  {
    id: "setup",
    title: "Setup: the table and the name",
    image: "setup-table.png",
    alt: "The Setup page on the Table step, with the spot name above the table view",
    steps: [
      "Choose a product and load an example, or open a TOML file. Loading a template replaces the entire spot, so save your edits first.",
      "Heads-up Postflop has six steps: Table, Start, Range, Tree, Profile and Solver. Preflop has four: Table, Range, Tree and Solver. Switch tabs or press Next.",
      "On the Table step, set the players, stacks, blinds, antes and the economics (cash or tournament).",
      "Table stack, blind, ante and rake-cap amounts default to BB. In those fields, enter an Nc suffix for exact chips; BB amounts are rounded to chips using the table's chip rounding setting.",
      "The name above the table names the spot, the run and the saved TOML (in the run id and file name, spaces and other symbols become _). Leave it empty to use the automatic name shown as its placeholder; it follows the spot.",
      "Postflop shows the replayed spot, board and two players left (OOP and IP). Preflop starts with forced bets, before anyone acts. There is no board or starting line.",
    ],
  },
  {
    id: "start",
    title: "Start: Postflop only",
    image: "setup-start.png",
    alt: "The Start step with a player's action popover open",
    steps: [
      "Press two seats on the table to pick a preflop history that leaves those two in, then pick the starting street and the postflop flow.",
      "Or build the line badge by badge: the next player's badge opens their legal actions; a bet or raise asks for the street total in BB.",
      "Press an earlier badge to go back to before that action. The line text stays editable.",
      "Choose opens the board picker. Cards past those the line deals are shown dimmed and ignored.",
    ],
  },
  {
    id: "range",
    title: "Range",
    image: "setup-range.png",
    alt: "The Range step with the OOP range on the grid",
    steps: [
      "Postflop: edit the two players left on the starting street. Swap OOP and IP exchanges their ranges.",
      "Preflop: select any seat on the table or in Range. An omitted range means all hands (random). Edit starting ranges, not a prescribed opening strategy.",
      "Write the range text, or paint the grid at the chosen paint weight; both edit the same range.",
    ],
  },
  {
    id: "tree",
    title: "Tree: bet sizes",
    image: "setup-tree.png",
    alt: "The Tree step with the bet size table",
    steps: [
      "Preflop uses a script for betting and continuation rules. Start from an example and check its legal sizes and all-in rules before solving.",
      "Postflop has a size table for bets and raises per street for OOP and IP. The info button explains the size notation.",
      "The Script tab edits the tree script the table writes; a script the table cannot hold is edited there. Ctrl+Space completes keywords, variables and sizes, hovering a word explains it, and the daemon's error is marked on its line.",
      "Below the table, No donk bets and Re-raises are all-in only reshape the tree, and each script param gets a field. For an all-in at every node, start the script with add bet [a] and add raise [a].",
    ],
  },
  {
    id: "viewer",
    title: "Tree viewer: Postflop only",
    image: "tree-viewer.png",
    alt: "The Tree card beside the steps, listing the flop's decisions",
    steps: [
      "Once validation passes, the Tree card lists every decision on a street: who acts and the pot, then each action with its size in BB and as a share of the pot (raises also as a multiple of the bet faced).",
      "Press an action, or use the arrow keys, to open or close the decision after it; the buttons at the top right open or close them all.",
      "Deal turn and Deal river pick the next card and show that street; the streets walked stay above as cards to go back to.",
    ],
  },
  {
    id: "profile",
    title: "Profile: Postflop only",
    steps: [
      "Leave Profile empty for an unrestricted solve. To model an opponent, select the target node and hands, then set the strategy lock, incentive or frequency target.",
      "Freeze upstream uses an existing solution as the base for decisions leading to a lock. Choose that run again when importing a config that needs it.",
      "Review the matched nodes in Results. Incentives can change payoffs, so a general-sum result is not an exploitability guarantee.",
    ],
  },
  {
    id: "solver",
    title: "Solver and saved data",
    steps: [
      "Choose a stopping target or iteration limit, threads, and a memory limit. A small example is a useful first run.",
      "Choose a checkpoint interval and whether to save a final checkpoint.",
      "Postflop: choose storage and streets to save. River decisions can be recomputed if omitted.",
      "Preflop: choose how to account for folded cards and approximate continuation values. Enable action EV before solving if you want class and action values in Results.",
      "Preflop is approximate. If there are two passes, the first builds an estimate for the second. Only the final pass tests the stopping target.",
    ],
  },
  {
    id: "validation",
    title: "Validation",
    image: "validation.png",
    alt: "The Validation card with the tree size and the memory estimate",
    steps: [
      "Each edit is validated by the daemon. A problem is marked on its step tab and shown under the field; Fix in opens that step.",
      "When it passes, check warnings and the memory estimate. Postflop reports terminals and storage. Preflop lists its strategy, tables and workspace; budget separately for three-way flop solves. Solve stays off while the estimate is over the memory limit.",
      "Save effective config downloads the config with its defaults filled in.",
    ],
  },
  {
    id: "toml",
    title: "TOML",
    image: "setup-toml.png",
    alt: "The Edit TOML view",
    steps: [
      "Edit TOML writes the whole document as TOML. Each readable edit updates the steps, and step edits rewrite it. The script inside it gets the same completion and hover, and errors are marked on their line.",
      "Open TOML and Save TOML read and write the document as a file. Opening a saved run.toml drops retired settings that match their fixed values. Load template starts from a template.",
      "The browser keeps the last validated draft. If an older draft cannot be read, use Reset draft or load a new example.",
      "Solve queues the validated spot and opens it on Runs.",
    ],
  },
  {
    id: "runs",
    title: "Runs",
    image: "runs.png",
    alt: "The Runs page with a finished run selected",
    steps: [
      "Runs lists every run with its state, newest first, including runs started from the command line in the same folder. Select one for its progress, convergence chart and artifacts.",
      "The first Preflop solve on a machine builds tables before its first iteration; Runs says so while it lasts.",
      "The convergence chart shows NashConv divided by two for Postflop or by the number of seats for Preflop. The unit is shown next to the metric. In Preflop, compare the final pass to the target; Internal measures are diagnostics.",
      "Cancel a queued or running run, or resume a stopped run with a checkpoint. Canceling a queued resume keeps its checkpoint.",
      "A stopped run can have a solution even if it did not finish. If no solution was saved, check the events and artifacts before attempting a resume.",
    ],
  },
  {
    id: "results",
    title: "Results: Preflop",
    image: "results-preflop.png",
    alt: "Preflop Results with the actions taken, the strategy grid and the Overview",
    steps: [
      "Select a saved run. Press an action to go down the tree, or a small card above the grid to return to that decision. Percentages on the path are weighted action frequencies.",
      "Cell height shows how much of a class reaches the decision, and its colors show the strategy. Range shows reach weight by seat, including after the last Preflop action. If saved, EV is the acting player's value from the start of the hand, before posting blinds.",
      "Overview lists the action totals and the ranges left. Select a class to see its details under Hand.",
      "A question mark means unknown or not stored. An empty cell has zero reach; its saved mix can be an untrained default. Export downloads the saved classes as CSV.",
      "The palette button changes the action colors of both solvers' results in this browser.",
    ],
  },
  {
    id: "postflop-results",
    title: "Results: Postflop",
    image: "results.png",
    alt: "The Results page with a strategy grid",
    steps: [
      "Press an action to go down the tree and pick a card at a chance node. Lock & re-solve opens beside the grid and creates a new run with a changed profile.",
      "The 13×13 grid shows the strategy, EV or range per hand class; the Hands tab lists the combos. Export saves the node's strategy as CSV.",
      "A run saved with Saved streets = no-rivers keeps no River strategies. Opening a River node solves that River on the spot from the stored reach, which can take a few seconds; moving within the same River then needs no wait, and picking a River card again solves it anew. The notice above the grid marks those strategies and EVs as recomputed, not the original solve's.",
    ],
  },
];

export function GuidePage() {
  return (
    <>
      <header className="page-header">
        <h1>Guide</h1>
      </header>
      <main className="page-body padded guide">
        <nav className="guide-toc" aria-label="Guide sections">
          {SECTIONS.map((section) => (
            <button
              key={section.id}
              type="button"
              className="guide-toc-item"
              onClick={() => document.getElementById(`guide-${section.id}`)?.scrollIntoView({ behavior: "smooth" })}
            >
              <Icon name="chevron-right" size={14} />
              {section.title}
            </button>
          ))}
        </nav>
        <div className="guide-sections">
          {SECTIONS.map((section) => (
            <section key={section.id} id={`guide-${section.id}`} className="guide-section">
              <h2>{section.title}</h2>
              <ol className="guide-steps">
                {section.steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
              {section.image && <img className="guide-shot" src={`guide/${section.image}`} alt={section.alt} />}
            </section>
          ))}
        </div>
      </main>
    </>
  );
}
