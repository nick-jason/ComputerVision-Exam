import { Icon } from "./Icon";
import { StateView } from "./StateView";

/** Showcase account: alerts of this browser session only, nothing is saved. */
export function SessionLog({ entries, onClear }: { entries: { time: string; text: string }[]; onClear: () => void }) {
  return (
    <section className="events-panel">
      <div className="events-head">
        <h2>Live session log</h2>
        <button
          type="button"
          className="secondary-btn tone tone-amber"
          disabled={entries.length === 0}
          onClick={onClear}
        >
          <Icon name="eraser" size={16} />
          Clear
        </button>
      </div>
      {entries.length === 0 ? (
        <StateView
          kind="empty"
          size="sm"
          icon="bell"
          title="No alerts this session"
          description="Alerts appear here while analysis is running and a behavior is detected."
        />
      ) : (
        <ul className="events-list" aria-live="polite">
          {entries.map((entry, index) => (
            <li key={`${entry.time}-${index}`}>
              <span>
                {entry.time} · <strong>{entry.text}</strong>
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">
        Showcase is live-only — this log stays in your browser and nothing is saved on the server.
      </p>
    </section>
  );
}
