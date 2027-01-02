import type { Bucket } from "../lib/dashboard";
import { percent } from "../lib/format";

/**
 * Columns over time, one series. The peak takes the accent (ties share it) and the only
 * printed value; every other value is in the tooltip and the hidden table.
 */
export function BarChart({ buckets, caption }: { buckets: Bucket[]; caption: string }) {
  const max = Math.max(...buckets.map((b) => b.count));
  const peak = max > 0 ? buckets.findIndex((b) => b.count === max) : -1;
  // Few enough axis labels that they never touch.
  const step = buckets.length <= 7 ? 1 : buckets.length <= 24 ? 6 : 7;
  const total = buckets.reduce((sum, b) => sum + b.count, 0);
  const events = (n: number) => `${n} ${n === 1 ? "event" : "events"}`;

  return (
    <div className="bar-chart">
      <div className="bar-plot" aria-hidden="true">
        {buckets.map((b, i) => (
          <div key={b.name} className="bar-slot" data-tooltip={`${b.name}: ${events(b.count)}${b.count > 0 ? ` (${percent(b.count, total)})` : ""}`}>
            {i === peak && <span className="bar-value">{b.count}</span>}
            <span className={max > 0 && b.count === max ? "bar is-peak" : "bar"} style={{ height: max ? `${(b.count / max) * 100}%` : 0 }} />
          </div>
        ))}
      </div>
      <div className="bar-axis" aria-hidden="true">
        {buckets.map((b, i) => (
          <span key={b.name}>{i % step === 0 && <span>{b.label}</span>}</span>
        ))}
      </div>
      {/* On a wrapper: a table ignores the 1px height and would stretch the page. */}
      <div className="visually-hidden">
        <table>
          <caption>{caption}</caption>
          <tbody>
            {buckets.map((b) => (
              <tr key={b.name}>
                <th scope="row">{b.name}</th>
                <td>{events(b.count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
