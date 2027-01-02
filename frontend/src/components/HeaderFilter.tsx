import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";

export interface HeaderFilterOption {
  value: string;
  label: string;
  count: number;
}

interface Props {
  /** Text shown in the header when nothing is filtered. */
  label: string;
  /** Label for the "show everything" row at the top of the menu. */
  allLabel: string;
  allCount: number;
  value: string; // "all" or one option value
  options: HeaderFilterOption[];
  onChange: (value: string) => void;
  /** Standalone button above a table instead of a column title; its menu lines up with the right edge. */
  field?: boolean;
}

/** Below this much room (px) the menu moves up instead of shrinking further. */
const MIN_MENU_HEIGHT = 280;

/**
 * Shared behaviour for table-header popovers: the menu is portalled to <body>
 * with fixed positioning (so the scrolling table wrapper can't clip it) and
 * closes on outside click, resize, or page scroll. It always stays inside the
 * window: it scrolls when taller than the room below the header, and moves up
 * when that room is very small.
 */
export function useHeaderPopover(alignRight = false) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<CSSProperties>({ top: 0, left: 0 });
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!open) return;
    const r = triggerRef.current?.getBoundingClientRect();
    const menu = menuRef.current;
    if (!r || !menu) return;
    const edge = 8;
    const top = Math.max(edge, Math.min(r.bottom + 6, window.innerHeight - edge - Math.min(menu.offsetHeight, MIN_MENU_HEIGHT)));
    setPos({
      top,
      left: Math.max(edge, Math.min(alignRight ? r.right - menu.offsetWidth : r.left, window.innerWidth - menu.offsetWidth - edge)),
      "--menu-room": `${window.innerHeight - top - edge}px`,
    } as CSSProperties);
  }, [open, alignRight]);

  useEffect(() => {
    if (!open) return;
    menuRef.current?.focus();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!menuRef.current?.contains(t) && !triggerRef.current?.contains(t)) setOpen(false);
    };
    const close = () => setOpen(false);
    const onScroll = (e: Event) => {
      if (!menuRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("resize", close);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("resize", close);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open]);

  return { open, setOpen, pos, triggerRef, menuRef };
}

/** Table-header filter: the column title is the trigger for a single-choice menu. */
export function HeaderFilter({ label, allLabel, allCount, value, options, onChange, field = false }: Props) {
  const { open, setOpen, pos, triggerRef, menuRef } = useHeaderPopover(field);
  const [activeIdx, setActiveIdx] = useState(0);

  const rows: HeaderFilterOption[] = [{ value: "all", label: allLabel, count: allCount }, ...options];
  const selected = options.find((o) => o.value === value);

  useLayoutEffect(() => {
    if (open) setActiveIdx(Math.max(0, rows.findIndex((o) => o.value === value)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const choose = (v: string, fromKeyboard = false) => {
    onChange(v);
    setOpen(false);
    if (fromKeyboard) triggerRef.current?.focus();
  };

  const onMenuKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIdx((i) => (i + 1) % rows.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIdx((i) => (i - 1 + rows.length) % rows.length);
    } else if (e.key === "Home") {
      e.preventDefault();
      setActiveIdx(0);
    } else if (e.key === "End") {
      e.preventDefault();
      setActiveIdx(rows.length - 1);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      choose(rows[activeIdx].value, true);
    }
  };

  useEffect(() => {
    if (open) menuRef.current?.querySelector(`[data-idx="${activeIdx}"]`)?.scrollIntoView({ block: "nearest" });
  }, [activeIdx, open]);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className={`${field ? "filter-btn" : "hf-trigger"}${value !== "all" ? " is-active" : ""}${open ? " is-open" : ""}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={field ? `${label}: ${selected?.label ?? allLabel}` : undefined}
        title={selected ? `${label}: ${selected.label}` : `Filter by ${label.toLowerCase()}`}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
      >
        <span>{selected ? selected.label : field ? allLabel : label}</span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open &&
        createPortal(
          <div
            ref={menuRef}
            className="hf-menu"
            role="listbox"
            aria-label={`Filter by ${label.toLowerCase()}`}
            aria-activedescendant={`hf-opt-${activeIdx}`}
            tabIndex={-1}
            style={pos}
            onKeyDown={onMenuKey}
          >
            <div className="hf-menu-title">Filter by {label.toLowerCase()}</div>
            {rows.map((o, i) => {
              const isSel = o.value === value;
              return (
                <div
                  key={o.value}
                  id={`hf-opt-${i}`}
                  data-idx={i}
                  role="option"
                  aria-selected={isSel}
                  className={`hf-option${isSel ? " is-selected" : ""}${i === activeIdx ? " is-active" : ""}${i === 0 ? " is-all" : ""}`}
                  onMouseEnter={() => setActiveIdx(i)}
                  onClick={() => choose(o.value)}
                >
                  <span className="hf-check" aria-hidden="true">
                    {isSel && <Icon name="check" size={14} />}
                  </span>
                  <span className="hf-label">{o.label}</span>
                  <span className="hf-count">{o.count}</span>
                </div>
              );
            })}
          </div>,
          document.body,
        )}
    </>
  );
}
