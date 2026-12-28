import { useState } from "react";
import { Button, IconButton, Popover, PopoverContent, PopoverTrigger } from "../cryst";
import { loadPalette, resetPalette, savePalette, type ActionPalette } from "../lib/actions";

const COLORS: { key: keyof ActionPalette; label: string }[] = [
  { key: "fold", label: "Fold" },
  { key: "passive", label: "Check and call" },
  { key: "small", label: "Smallest bet or raise" },
  { key: "large", label: "Largest bet or raise" },
];

/** Chooses the strategy colors of this browser. */
export function ActionColors() {
  const [palette, setPalette] = useState(loadPalette);
  const change = (next: ActionPalette) => {
    setPalette(next);
    savePalette(next);
  };
  return (
    <Popover align="end">
      <PopoverTrigger>
        <IconButton icon="palette" label="Action colors" variant="outline" />
      </PopoverTrigger>
      <PopoverContent>
        <div className="stack" style={{ gap: 12, minWidth: 220 }}>
          {COLORS.map(({ key, label }) => (
            <label key={key} className="row" style={{ gap: 12 }}>
              <span className="grow">{label}</span>
              <input type="color" className="color-input" value={palette[key]}
                onChange={(event) => change({ ...palette, [key]: event.target.value })} />
            </label>
          ))}
          <span className="muted meta">Sizes in between take a shade between the last two. Saved in this browser.</span>
          <Button variant="outline" size="sm" onClick={() => setPalette(resetPalette())}>Reset to default</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
