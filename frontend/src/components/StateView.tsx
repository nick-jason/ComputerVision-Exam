import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export type StateKind = "loading" | "empty" | "no-results" | "error";

const DEFAULT_ICON: Record<Exclude<StateKind, "loading">, IconName> = {
  empty: "inbox",
  "no-results": "search",
  error: "info",
};

/**
 * Shared placeholder for lists and panels: loading, empty, no filter results, error.
 *
 * - `size="lg"` (default): a dashed card for a page's main list.
 * - `size="sm"`: a compact inline version for side panels and job details.
 * - `bare`: borderless soft fill, when a nearby element is already the call to action.
 */
export function StateView({
  kind,
  title,
  description,
  icon,
  action,
  size = "lg",
  bare = false,
}: {
  kind: StateKind;
  title: string;
  description?: ReactNode;
  icon?: IconName;
  action?: ReactNode;
  size?: "lg" | "sm";
  /** No border, soft fill: for when something nearby is already the call to action. */
  bare?: boolean;
}) {
  return (
    <div
      className={`state-view state-${kind} state-${size}${bare ? " state-bare" : ""}`}
      role={kind === "error" ? "alert" : "status"}
      aria-live="polite"
      aria-busy={kind === "loading" || undefined}
    >
      <span className="state-icon" aria-hidden="true">
        {kind === "loading" ? (
          <span className="state-spinner" />
        ) : (
          <Icon name={icon ?? DEFAULT_ICON[kind]} size={size === "sm" ? 18 : 24} />
        )}
      </span>
      <div className="state-text">
        <p className="state-title">{title}</p>
        {description && <p className="state-desc">{description}</p>}
      </div>
      {action && <div className="state-actions">{action}</div>}
    </div>
  );
}
