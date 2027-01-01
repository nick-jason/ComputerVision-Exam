import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

type Placement = "top" | "bottom" | "right";

interface Tip {
  text: string;
  rect: DOMRect;
  placement: "top" | "right";
}

interface Pos {
  top: number;
  left: number;
  placement: Placement;
  arrow: number;
}

const GAP = 10;
const EDGE = 8;

/** True when the element (or any ancestor) is not rendered, e.g. `display: none`. */
function isHidden(el: Element | null): boolean {
  return !el || el.getClientRects().length === 0;
}

/**
 * Renders tooltips for every `[data-tooltip]` element in a fixed layer on
 * <body>, so scroll containers and `overflow: hidden` cells can't clip them.
 * Look matches the Sokrates admission tooltip (nbTooltip / sidebar tooltip).
 *
 * Attributes on the host element:
 * - `data-tooltip`              — the text.
 * - `data-tooltip-placement`    — `top` (default; flips below when there's no
 *                                 room) or `right` (sidebar items).
 * - `data-tooltip-when-hidden`  — a selector inside the host; the tooltip only
 *                                 shows while that element is hidden (e.g. the
 *                                 nav label in the compact sidebar rail).
 *
 * Mount once near the app root.
 */
export function TooltipLayer() {
  const [tip, setTip] = useState<Tip | null>(null);
  const [pos, setPos] = useState<Pos | null>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let current: HTMLElement | null = null;
    const show = (el: HTMLElement | null) => {
      current = el;
      const text = el?.getAttribute("data-tooltip")?.trim();
      const whenHidden = el?.getAttribute("data-tooltip-when-hidden");
      if (!el || !text || (whenHidden && !isHidden(el.querySelector(whenHidden)))) {
        setTip(null);
        return;
      }
      const placement = el.getAttribute("data-tooltip-placement") === "right" ? "right" : "top";
      setTip({ text, rect: el.getBoundingClientRect(), placement });
    };
    const findHost = (t: EventTarget | null) =>
      t instanceof Element ? (t.closest("[data-tooltip]") as HTMLElement | null) : null;

    const onOver = (e: MouseEvent) => show(findHost(e.target));
    const onFocusIn = (e: FocusEvent) => {
      const el = findHost(e.target);
      if (el?.matches(":focus-visible")) show(el);
    };
    const hide = () => show(null);
    // Hide only for events from the shown host (focus leaving it) or a press
    // outside it, so Tab/presses elsewhere don't kill a hovered tooltip.
    const onFocusOut = (e: FocusEvent) => {
      if (current?.contains(e.target as Node)) hide();
    };
    const onMouseDown = (e: MouseEvent) => {
      if (!current?.contains(e.target as Node)) hide();
    };

    document.addEventListener("mouseover", onOver);
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    document.addEventListener("mousedown", onMouseDown);
    document.documentElement.addEventListener("mouseleave", hide);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    window.addEventListener("hashchange", hide);
    return () => {
      document.removeEventListener("mouseover", onOver);
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", onFocusOut);
      document.removeEventListener("mousedown", onMouseDown);
      document.documentElement.removeEventListener("mouseleave", hide);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
      window.removeEventListener("hashchange", hide);
    };
  }, []);

  useLayoutEffect(() => {
    const b = bubbleRef.current;
    if (!tip || !b) {
      setPos(null);
      return;
    }
    const { width, height } = b.getBoundingClientRect();
    const r = tip.rect;

    if (tip.placement === "right") {
      const center = r.top + r.height / 2;
      const top = Math.max(EDGE, Math.min(center - height / 2, window.innerHeight - height - EDGE));
      setPos({ top, left: r.right + GAP, placement: "right", arrow: center - top });
      return;
    }

    const below = r.top - height - GAP < EDGE;
    const top = below ? r.bottom + GAP : r.top - height - GAP;
    const center = r.left + r.width / 2;
    const left = Math.max(EDGE, Math.min(center - width / 2, window.innerWidth - width - EDGE));
    setPos({ top, left, placement: below ? "bottom" : "top", arrow: center - left });
  }, [tip]);

  if (!tip) return null;
  return createPortal(
    <div
      // New element per anchor, so the entry animation replays when moving between items.
      key={`${tip.text}|${tip.rect.top}|${tip.rect.left}`}
      ref={bubbleRef}
      role="tooltip"
      className={`tooltip-bubble${pos ? ` is-shown is-${pos.placement}` : ""}`}
      style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999, ["--arrow" as string]: `${pos?.arrow ?? 0}px` }}
    >
      {tip.text}
    </div>,
    document.body,
  );
}
