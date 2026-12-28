import { useState } from "react";
import { PRODUCTS, type GameKind } from "../api/types";
import { Button, Dialog, Tabs } from "../cryst";
import { fieldText, getAt, readDoc, TEMPLATES, type Doc } from "../lib/config";
import { parseBoard } from "../lib/cards";
import { amountDisplay } from "../lib/format";
import { Board } from "./common";

/** Each shipped example with what it sets up, read once at load. */
const ENTRIES = TEMPLATES.map((template) => {
  const doc = readDoc(template.text);
  const text = (path: string[]) => fieldText(getAt(doc, path));
  return {
    ...template,
    doc,
    title: text(["meta", "name"]) || template.text.match(/^# (.+)/)?.[1] || template.name,
    table: `${text(["table", "players"])} players · ${amountDisplay(getAt(doc, ["table", "stack"]), Number(getAt(doc, ["table", "bb_chips"]) ?? 1000), text(["table", "chip_rounding"]) || "nearest") || "?"} BB · ${text(["economics", "kind"]) || "cash"}`,
    line: text(["spot", "line"]) || "Preflop root",
    board: parseBoard(text(["spot", "board"])) ?? [],
  };
});

export function TemplateDialog({ gameKind, onClose, onPick }: {
  gameKind: GameKind; onClose: () => void; onPick: (doc: Doc) => void;
}) {
  const [kind, setKind] = useState<string>(gameKind);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="Load template"
      description="Choose an example to replace the entire current input. Cancel keeps your edits."
      icon="template"
      closeLabel="Close"
      className="template-dialog"
      footer={
        <Button variant="outline" onClick={onClose}>
          Cancel
        </Button>
      }
    >
      <Tabs variant="pill" items={Object.entries(PRODUCTS).map(([id, { label }]) => ({ id, label }))}
        value={kind} onValueChange={setKind} />
      <div className="template-list">
        {ENTRIES.filter((entry) => entry.gameKind === kind).map((entry) => (
          <button key={entry.name} type="button" className="template-row" onClick={() => onPick(entry.doc)}>
            <span className="template-title">{entry.title}</span>
            <span className="muted mono meta">
              {entry.name} · {entry.table}
            </span>
            <span className="row" style={{ gap: 8 }}>
              <span className="mono meta">{entry.line}</span>
              <Board cards={entry.board} small />
            </span>
          </button>
        ))}
      </div>
    </Dialog>
  );
}
