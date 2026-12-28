import { useState } from "react";
import { EmptyState } from "../cryst";
import { significant } from "../lib/format";

const W = 420;
const H = 200;
const PAD = { left: 48, right: 16, top: 12, bottom: 28 };

/**
 * Stopping metric against iteration. Use a linear axis if the series reaches zero.
 * Points are drawn where
 * they were measured: P1's automatic cadence evaluates at uneven intervals
 * (docs/app-architecture.md §5.1), so nothing here assumes a fixed step.
 */
export function ConvergenceChart({
  title,
  points,
  target,
  unit,
  empty,
}: {
  title: string;
  points: { x: number; y: number }[];
  target: number | null;
  unit: string;
  /** Shown in place of the plot while there are no points. */
  empty: { title: string; description?: string };
}) {
  const [hover, setHover] = useState<number | null>(null);
  const tipPoint = points[hover ?? points.length - 1];
  return (
    <div className="chart-panel">
      <div className="row wrap" style={{ alignItems: "baseline" }}>
        <h3>{title}</h3>
        <span className="grow" />
        {tipPoint && (
          <span className="mono meta muted">
            iteration {tipPoint.x} · {significant(tipPoint.y)}
            {unit}
          </span>
        )}
      </div>
      {points.length === 0 ? (
        <EmptyState size="sm" icon="chart-line" title={empty.title} description={empty.description} />
      ) : (
        <Plot title={title} points={points} target={target} onHover={setHover} />
      )}
    </div>
  );
}

function Plot({
  title,
  points,
  target,
  onHover,
}: {
  title: string;
  points: { x: number; y: number }[];
  target: number | null;
  onHover: (index: number | null) => void;
}) {
  let min = target ?? Infinity;
  let max = target ?? -Infinity;
  let maxX = 1;
  for (const point of points) {
    min = Math.min(min, point.y);
    max = Math.max(max, point.y);
    maxX = Math.max(maxX, point.x);
  }
  const log = min > 0;
  const top = log ? Math.ceil(Math.log10(max)) : Math.max(max, 0) || (min < 0 ? 0 : 1);
  const bottom = log ? Math.min(Math.floor(Math.log10(min)), top - 1) : min;
  const x = (v: number) => PAD.left + (v / maxX) * (W - PAD.left - PAD.right);
  const y = (v: number) => PAD.top + ((top - (log ? Math.log10(v) : v)) / (top - bottom)) * (H - PAD.top - PAD.bottom);
  const ticks = log ? Array.from({ length: top - bottom + 1 }, (_, i) => 10 ** (top - i))
    : Array.from({ length: 5 }, (_, i) => top - (top - bottom) * i / 4);
  const line = points.map((p) => `${x(p.x).toFixed(1)},${y(p.y).toFixed(1)}`).join(" ");
  return (
    <svg
      className="chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`${title} by iteration`}
      onMouseLeave={() => onHover(null)}
    >
      {ticks.map((tick) => (
        <g key={tick}>
          <line className="grid" x1={PAD.left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} />
          <text className="tick" x={PAD.left - 6} y={y(tick) + 4} textAnchor="end">
            {significant(tick)}
          </text>
        </g>
      ))}
      {(maxX === 1 ? [0, 1] : [0, Math.round(maxX / 2), maxX]).map((iteration) => (
        <text key={iteration} className="tick" x={x(iteration)} y={H - 8} textAnchor="middle">
          {iteration}
        </text>
      ))}
      {target && target > 0 && (
        <g>
          <line className="target" x1={PAD.left} x2={W - PAD.right} y1={y(target)} y2={y(target)} />
          <text className="label" x={W - PAD.right} y={y(target) - 6} textAnchor="end">
            Target {significant(target)}
          </text>
        </g>
      )}
      <polyline className="series" points={line} />
      {points.map((p, i) => (
        <g key={i}>
          <circle className="point" cx={x(p.x)} cy={y(p.y)} r={3} />
          <circle className="hit" cx={x(p.x)} cy={y(p.y)} r={10} onMouseEnter={() => onHover(i)} />
        </g>
      ))}
    </svg>
  );
}
