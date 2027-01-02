import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";
import { useHeaderPopover } from "./HeaderFilter";
import {
  TIME_FILTER_ALL,
  TIME_PRESETS,
  inTimeRange,
  timeBounds,
  timeFilterLabel,
  timeFilterShortLabel,
  type TimeFilterValue,
  type TimeSort,
} from "../lib/timeFilter";

interface Props {
  /** Header text when no range is applied. */
  label?: string;
  value: TimeFilterValue;
  onChange: (value: TimeFilterValue) => void;
  sort: TimeSort;
  onSortChange: (sort: TimeSort) => void;
  /** Timestamps the presets are counted against (already filtered by the other columns). */
  timestamps: string[];
}

/** Time column header: quick ranges with counts, a custom from–to range, and sort order. */
export function TimeFilter({ label = "Time", value, onChange, sort, onSortChange, timestamps }: Props) {
  const { open, setOpen, pos, triggerRef, menuRef } = useHeaderPopover();
  const [from, setFrom] = useState(value.from);
  const [to, setTo] = useState(value.to);

  // Re-seed the custom inputs from the applied value every time the menu opens.
  useEffect(() => {
    if (open) {
      setFrom(value.from);
      setTo(value.to);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const now = Date.now();
  const countFor = (v: TimeFilterValue) => {
    const b = timeBounds(v, now);
    return timestamps.reduce((n, ts) => n + (inTimeRange(ts, b) ? 1 : 0), 0);
  };

  const customInvalid = (!from && !to) || (!!from && !!to && from > to);
  const filtered = value.preset !== "all";

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`hf-trigger${filtered ? " is-active" : ""}${open ? " is-open" : ""}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={filtered ? `${label}: ${timeFilterLabel(value)}` : "Filter or sort by time"}
        onClick={() => setOpen((o) => !o)}
      >
        <span>{filtered ? timeFilterShortLabel(value) : label}</span>
        {/* {sort === "oldest" && <span className="hf-sort-hint" aria-label="oldest first">↑</span>} */}
        <Icon name="chevronDown" size={14} />
      </button>
      {open &&
        createPortal(
          <div
            ref={menuRef}
            className="hf-menu tf-menu"
            role="dialog"
            aria-label="Filter and sort by time"
            tabIndex={-1}
            style={pos}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                close();
              }
            }}
          >
            <div className="tf-col">
              <div className="hf-menu-title">Show from</div>
              {TIME_PRESETS.map((p) => {
                const v: TimeFilterValue = { ...TIME_FILTER_ALL, preset: p.value };
                const isSel = value.preset === p.value;
                return (
                  <button
                    key={p.value}
                    type="button"
                    className={`hf-option${isSel ? " is-selected" : ""}${p.value === "all" ? " is-all" : ""}`}
                    aria-pressed={isSel}
                    onClick={() => {
                      onChange(v);
                      setOpen(false);
                    }}
                  >
                    <span className="hf-check" aria-hidden="true">
                      {isSel && <Icon name="check" size={14} />}
                    </span>
                    <span className="hf-label">{p.label}</span>
                    <span className="hf-count">{countFor(v)}</span>
                  </button>
                );
              })}
            </div>
            <div className="tf-col">
              <div className="hf-menu-title">Sort</div>
              <div className="tf-seg" role="group" aria-label="Sort order">
                {(["newest", "oldest"] as TimeSort[]).map((s) => (
                  <button
                    key={s}
                    type="button"
                    className={sort === s ? "is-on" : undefined}
                    aria-pressed={sort === s}
                    onClick={() => onSortChange(s)}
                  >
                    {s === "newest" ? "Newest first" : "Oldest first"}
                  </button>
                ))}
              </div>

              <form
                className={`tf-custom${value.preset === "custom" ? " is-selected" : ""}`}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (customInvalid) return;
                  onChange({ preset: "custom", from, to });
                  setOpen(false);
                }}
              >
                <div className="hf-menu-title">Custom range</div>
                <label>
                  <span>From</span>
                  <input type="datetime-local" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
                </label>
                <label>
                  <span>To</span>
                  <input type="datetime-local" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
                </label>
                {!!from && !!to && from > to && <p className="tf-error">"From" must be before "To".</p>}
                <div className="tf-actions">
                  {value.preset !== "all" && (
                    <button
                      type="button"
                      className="tf-clear"
                      onClick={() => {
                        onChange(TIME_FILTER_ALL);
                        setOpen(false);
                      }}
                    >
                      Clear filter
                    </button>
                  )}
                  <button type="submit" className="tf-apply" disabled={customInvalid}>
                    Apply range
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
