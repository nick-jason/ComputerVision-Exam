import { useState } from "react";
import { percent } from "../lib/format";

export interface Slice {
  name: string;
  count: number;
}

const GAP = 1.2; // between slices, in percent of the ring

/**
 * Shares of a whole. The first slice takes the accent.
 * The centre shows the first slice, or the one under the pointer (ring or legend).
 */
export function Donut({ slices, label, legend = true }: { slices: Slice[]; label: string; legend?: boolean }) {
  const [hovered, setHovered] = useState<string | null>(null);
  const shown = slices.find((s) => s.name === hovered); // gone when the period changed
  const total = slices.reduce((sum, s) => sum + s.count, 0);
  const filled = slices.filter((s) => s.count > 0).length;
  let start = 0;
  return (
    <div className={shown ? "donut is-hovering" : "donut"} onPointerLeave={() => setHovered(null)}>
      <div className="donut-ring">
        <svg viewBox="0 0 100 100" aria-hidden="true">
          {slices.map(({ name, count }, i) => {
            const share = (count / total) * 100;
            const offset = -start;
            start += share;
            if (count === 0) return null;
            return (
              <circle
                key={name}
                className={shown?.name === name ? `slice-${i + 1} is-on` : `slice-${i + 1}`}
                cx="50"
                cy="50"
                r="43"
                pathLength="100"
                strokeDasharray={filled === 1 ? undefined : `${Math.max(share - GAP, 0.6)} 100`}
                strokeDashoffset={offset}
                onPointerEnter={() => setHovered(name)}
              />
            );
          })}
        </svg>
        <p>
          <strong>{percent((shown ?? slices[0]).count, total)}</strong>
          <span>{shown ? shown.name : label}</span>
        </p>
      </div>
      {legend && (
        <ul className="donut-legend">
          {slices.map(({ name, count }, i) => (
            <li key={name} className={shown?.name === name ? "is-on" : undefined} onPointerEnter={() => setHovered(name)}>
              <span className={`donut-dot slice-${i + 1}`} aria-hidden="true" />
              <span>{name}</span>
              <span className="donut-count">{count}</span>
              <strong>{percent(count, total)}</strong>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
