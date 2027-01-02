import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";

const FOCUSABLE =
  "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])";

/** `alert`: small dialog without the title bar; the content shows its own title and ways to close. */
export function Modal({ title, onClose, children, alert }: { title: string; onClose: () => void; children: ReactNode; alert?: boolean }) {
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
        className={alert ? "viewer-card confirm-card" : "viewer-card"}
        role={alert ? "alertdialog" : "dialog"}
        aria-modal="true"
        aria-label={title}
        aria-describedby={alert ? "confirm-message" : undefined}
        tabIndex={-1}
      >
        {!alert && (
          <div className="viewer-head">
            <strong>{title}</strong>
            <button type="button" className="icon-btn" onClick={onClose} aria-label="Close" title="Close">
              <Icon name="x" />
            </button>
          </div>
        )}
        {children}
      </div>
    </div>,
    document.body,
  );
}

/** Replacement for window.confirm: warning sign, question, two buttons. Focus starts on the safe one.
 *   `requireText` forces typing a word (e.g. DELETE). */
export function ConfirmDialog(props: {
  title: string;
  message: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  requireText?: string;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal title={props.title} onClose={props.onClose} alert>
      <form
        className="confirm-form"
        onSubmit={(e) => {
          e.preventDefault();
          const typed = new FormData(e.currentTarget).get("typed");
          if (props.requireText && typed !== props.requireText) return;
          props.onConfirm();
        }}
      >
        <svg className="confirm-sign" viewBox="0 0 88 88" aria-hidden="true">
          <circle cx="44" cy="44" r="41" />
          <path d="M44 23v27" />
          <path d="M44 63.5h.01" />
        </svg>
        <h2>{props.title}</h2>
        <p id="confirm-message">{props.message}</p>
        {props.requireText && (
          <input name="typed" autoFocus placeholder={`Type ${props.requireText}`} autoComplete="off" />
        )}
        <div className="confirm-actions">
          <button type="button" className="secondary-btn" onClick={props.onClose}>
            {props.cancelLabel ?? "Cancel"}
          </button>
          <button type="submit" className="stop-btn">
            {props.confirmLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}
