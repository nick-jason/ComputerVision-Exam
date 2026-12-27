import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

interface Tip {
  text: string;
  rect: DOMRect;
}

/**
 * Renders tooltips for every `[data-tooltip]` element in a fixed layer on
 * <body>, so scroll containers and `overflow: hidden` cells can't clip them.
 * Shows above the element, or below when there's no room above; stays on screen.
 * Mount once near the app root.
 */
export function TooltipLayer() {
  const [tip, setTip] = useState<Tip | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number; below: boolean } | null>(null);
  const bubbleRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let current: HTMLElement | null = null;
    const show = (el: HTMLElement | null) => {
      current = el;
      const text = el?.getAttribute("data-tooltip");
      setTip(el && text ? { text, rect: el.getBoundingClientRect() } : null);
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
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      document.removeEventListener("mouseover", onOver);
      document.removeEventListener("focusin", onFocusIn);
      document.removeEventListener("focusout", onFocusOut);
      document.removeEventListener("mousedown", onMouseDown);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, []);

  useLayoutEffect(() => {
    const b = bubbleRef.current;
    if (!tip || !b) {
      setPos(null);
      return;
    }
    const gap = 9;
    const { width, height } = b.getBoundingClientRect();
    const below = tip.rect.top - height - gap < 8;
    const top = below ? tip.rect.bottom + gap : tip.rect.top - height - gap;
    const center = tip.rect.left + tip.rect.width / 2;
    const left = Math.max(8, Math.min(center - width / 2, window.innerWidth - width - 8));
    setPos({ top, left, below });
  }, [tip]);

  if (!tip) return null;
  const arrowLeft = pos ? tip.rect.left + tip.rect.width / 2 - pos.left : 0;
  return createPortal(
    <div
      ref={bubbleRef}
      role="tooltip"
      className={`tooltip-bubble${pos ? " is-shown" : ""}${pos?.below ? " is-below" : ""}`}
      style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999, ["--arrow-x" as string]: `${arrowLeft}px` }}
    >
      {tip.text}
    </div>,
    document.body,
  );
}
