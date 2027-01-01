import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";

const FOCUSABLE =
  "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])";

export function Modal({ title, onClose, children, narrow }: { title: string; onClose: () => void; children: ReactNode; narrow?: boolean }) {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const returnFocusRef = useRef<Element | null>(null);

  // Move focus into the dialog on open and back to the trigger on close.
  useEffect(() => {
    returnFocusRef.current = document.activeElement;
    const card = cardRef.current;
    // Respect an autoFocus inside the dialog content (e.g. the DELETE input).
    if (card && !card.contains(document.activeElement)) {
      const first = card.querySelector<HTMLElement>(FOCUSABLE);
      (first ?? card).focus();
    }
    return () => {
      const target = returnFocusRef.current;
      if (target instanceof HTMLElement) target.focus();
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
        return;
      }
      if (e.key !== "Tab") return;
      const card = cardRef.current;
      if (!card) return;
      const items = Array.from(card.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (el) => !el.hasAttribute("disabled"),
      );
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // On <body>, so no page container can clip it or stack above it.
  return createPortal(
    <div className="viewer-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={cardRef}
        className={narrow ? "viewer-card narrow" : "viewer-card"}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
      >
        <div className="viewer-head">
          <strong>{title}</strong>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close" title="Close">
            <Icon name="x" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

/** Replacement for window.confirm; `requireText` forces typing a word (e.g. DELETE). */
export function ConfirmDialog(props: {
  title: string;
  message: string;
  confirmLabel: string;
  requireText?: string;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal title={props.title} onClose={props.onClose} narrow>
      <form
        className="confirm-form"
        onSubmit={(e) => {
          e.preventDefault();
          const typed = new FormData(e.currentTarget).get("typed");
          if (props.requireText && typed !== props.requireText) return;
          props.onConfirm();
        }}
      >
        <p>{props.message}</p>
        {props.requireText && (
          <input name="typed" autoFocus placeholder={`Type ${props.requireText}`} autoComplete="off" />
        )}
        <div className="events-actions confirm-actions">
          <button type="button" className="secondary-btn tone tone-slate" onClick={props.onClose}>Cancel</button>
          <button type="submit" className="danger-btn">
            <Icon name="trash" size={16} />
            {props.confirmLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}
