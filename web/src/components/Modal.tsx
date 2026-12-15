import { useEffect } from "react";
import type { ReactNode } from "react";

export function Modal({ title, onClose, children, narrow }: { title: string; onClose: () => void; children: ReactNode; narrow?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="viewer-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className={narrow ? "viewer-card narrow" : "viewer-card"} role="dialog" aria-modal="true" aria-label={title}>
        <div className="viewer-head">
          <strong>{title}</strong>
        </div>
        {children}
      </div>
    </div>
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
          <button type="button" className="secondary-btn" onClick={props.onClose}>Cancel</button>
          <button type="submit" className="danger-btn">{props.confirmLabel}</button>
        </div>
      </form>
    </Modal>
  );
}
