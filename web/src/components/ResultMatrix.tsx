import { displayAmount } from "../lib/format";

/** Pot values are whole chips even though the solution API reports them in BB. */
export function PotAmount({ value, bbChips }: { value: number; bbChips: number }) {
  const amount = displayAmount(value, bbChips);
  return <>{amount.endsWith("c") ? amount : `${amount} BB`}</>;
}

/** EV tint: success/destructive mixed into muted, stronger with |EV|; `strong` fills take light text. */
export function evTint(ev: number, low: number, high: number): { background: string; strong: boolean } {
  const span = Math.max(Math.abs(low), Math.abs(high), 1e-9);
  const share = Math.round(15 + 85 * Math.min(1, Math.abs(ev) / span));
  return {
    background: `color-mix(in oklab, var(${ev >= 0 ? "--success" : "--destructive"}) ${share}%, var(--muted))`,
    strong: share >= 60,
  };
}

/** Each action takes its share of the sum, including for rounded or unnormalized masses. */
export function Segments({ values, colors }: { values: number[]; colors: string[] }) {
  const total = values.reduce((sum, v) => sum + Math.max(v, 0), 0);
  if (total <= 0) return null;
  return values.map((v, a) =>
    v > 0 ? <span key={a} style={{ width: `${(v / total) * 100}%`, background: colors[a] }} /> : null,
  );
}

export function MixBar({ shares, colors, label }: { shares: number[]; colors: string[]; label: string }) {
  return (
    <div className="mix-bar" role="img" aria-label={label}>
      <Segments values={shares} colors={colors} />
    </div>
  );
}

export function Legend({ items }: { items: { color: string; label: string }[] }) {
  return (
    <>
      {items.map((item) => (
        <span key={item.label} className="legend-item">
          <span className="swatch" style={{ background: item.color }} />
          {item.label}
        </span>
      ))}
    </>
  );
}
