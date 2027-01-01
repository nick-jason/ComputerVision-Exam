import { Fragment, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { LIVE_STATE_LABEL, type LiveState } from "../lib/liveState";
import { readNavCollapsed, saveNavCollapsed } from "../lib/navCollapsed";
import type { Page } from "../lib/routes";
import type { Theme } from "../lib/theme";
import type { User } from "../types";
import { ThemeToggle } from "./ThemeToggle";
import { TooltipLayer } from "./TooltipLayer";

const NAV: { group: string; items: { page: Page; label: string; ownerOnly?: boolean }[] }[] = [
  { group: "Overview", items: [{ page: "dashboard", label: "Dashboard", ownerOnly: true }] },
  {
    group: "Live",
    items: [
      { page: "live", label: "Live" },
      { page: "logs", label: "Event Log", ownerOnly: true },
    ],
  },
  {
    group: "Video Analysis",
    items: [
      { page: "analysis", label: "Video Analysis" },
      { page: "results", label: "Analysis Results" },
    ],
  },
];

function NavIcon({ kind }: { kind: Page }) {
  const common = {
    viewBox: "0 0 24 24",
    width: 20,
    height: 20,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  if (kind === "dashboard") {
    return (
      <svg {...common}>
        <rect x="4" y="4" width="7" height="9" rx="1.5" />
        <rect x="14" y="4" width="6" height="5" rx="1.5" />
        <rect x="14" y="12" width="6" height="8" rx="1.5" />
        <rect x="4" y="16" width="7" height="4" rx="1.5" />
      </svg>
    );
  }
  if (kind === "live") {
    return (
      <svg {...common}>
        <rect x="3" y="7" width="12" height="10" rx="2" />
        <path d="M15 10.5l6-3v9l-6-3" />
      </svg>
    );
  }
  if (kind === "analysis") {
    return (
      <svg {...common}>
        <path d="M12 15V4m0 0L8 8m4-4l4 4" />
        <path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />
      </svg>
    );
  }
  if (kind === "results") {
    return (
      <svg {...common}>
        <path d="M5 20v-6M11 20V6M17 20v-9" />
        <path d="M3 20h18" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M9 6h12M9 12h12M9 18h12" />
      <circle cx="4" cy="6" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="4" cy="12" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="4" cy="18" r="1.3" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** Header, sidebar and account menu around the current page. */
export function AppShell({
  user,
  view,
  liveState,
  theme,
  onToggleTheme,
  onLogout,
  children,
}: {
  user: User;
  view: Page;
  /** null hides the status: nothing is shown while the camera is off. */
  liveState: LiveState | null;
  theme: Theme;
  onToggleTheme: () => void;
  onLogout: () => void;
  children: ReactNode;
}) {
  const [navCollapsed, setNavCollapsed] = useState(readNavCollapsed);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const accountRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onHash = () => setMobileNavOpen(false);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNavOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileNavOpen]);

  // Account menu closes on an outside click or Escape.
  useEffect(() => {
    if (!accountOpen) return;
    const onPointer = (e: PointerEvent) => {
      if (!accountRef.current?.contains(e.target as Node)) setAccountOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setAccountOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("keydown", onKey);
    };
  }, [accountOpen]);

  function toggleNav(): void {
    setNavCollapsed((prev) => {
      const next = !prev;
      saveNavCollapsed(next);
      return next;
    });
  }

  // Hamburger: icon rail on desktop, slide-in drawer on narrow screens.
  function handleMenuToggle(): void {
    if (window.matchMedia("(max-width: 900px)").matches) setMobileNavOpen((open) => !open);
    else toggleNav();
  }

  const isOwner = user.role === "owner";
  const liveStateLabel = liveState && LIVE_STATE_LABEL[liveState];
  const statusTone = liveState && { live: "online", connecting: "away", ready: "ready" }[liveState];
  const shellClass = ["app-shell", navCollapsed && "collapsed", mobileNavOpen && "nav-open"].filter(Boolean).join(" ");

  return (
    <div className={shellClass}>
      <TooltipLayer />
      <header className="app-header">
        <div className="header-left">
          <button
            type="button"
            className="sidebar-toggle"
            onClick={handleMenuToggle}
            aria-controls="app-sidebar"
            aria-label="Toggle sidebar"
            title="Toggle sidebar"
          >
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              <path d="M4 7h16M4 12h16M4 17h16" />
            </svg>
          </button>
          <a className="header-logo" href="#/live">
            <span className="brand-mark" aria-hidden="true" />
            <span className="header-title">LiveComputerVision</span>
          </a>
        </div>
        <div className="header-right">
          {liveState && (
            <span className={`status-indicator ${statusTone}`} aria-live="polite">
              <span className="status-dot" aria-hidden="true" />
              <span className="status-text">{liveStateLabel}</span>
            </span>
          )}
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
          <div className="account" ref={accountRef}>
            <button
              type="button"
              className={accountOpen ? "user-pill open" : "user-pill"}
              onClick={() => setAccountOpen((open) => !open)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              aria-controls="account-menu"
              title="Account"
            >
              <span className="user-meta">
                <strong>{user.username}</strong>
                <span>{user.role}</span>
              </span>
              <span className="avatar" aria-hidden="true">{user.username.charAt(0)}</span>
            </button>
            {accountOpen && (
              <div className="context-menu" id="account-menu" role="menu" aria-label="Account">
                <div className="context-menu-head">
                  <span className="avatar" aria-hidden="true">{user.username.charAt(0)}</span>
                  <span className="context-menu-user">
                    <strong>{user.username}</strong>
                    <span>{user.role}</span>
                  </span>
                </div>
                <button type="button" role="menuitem" className="context-menu-item danger" onClick={onLogout}>
                  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3" />
                    <path d="M16 17l5-5-5-5M21 12H9" />
                  </svg>
                  Log out
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <aside className="sidebar" id="app-sidebar">
        <nav className="sidebar-nav" aria-label="Pages">
          {NAV.filter(({ items }) => isOwner || items.some((item) => !item.ownerOnly)).map(({ group, items }) => (
            <Fragment key={group}>
              <span className="nav-group-label">{group}</span>
              {items
                .filter((item) => isOwner || !item.ownerOnly)
                .map(({ page, label }) => (
                  <a
                    key={page}
                    href={`#/${page}`}
                    className={view === page ? "nav-btn active" : "nav-btn"}
                    aria-current={view === page ? "page" : undefined}
                    aria-label={label}
                    data-tooltip={label}
                    data-tooltip-placement="right"
                    data-tooltip-when-hidden=".nav-label"
                  >
                    <span className="nav-icon"><NavIcon kind={page} /></span>
                    <span className="nav-label">{label}</span>
                  </a>
                ))}
            </Fragment>
          ))}
        </nav>
      </aside>
      <div className="sidebar-backdrop" onClick={() => setMobileNavOpen(false)} aria-hidden="true" />

      <div className="content">
        <div className="content-inner">{children}</div>
      </div>
    </div>
  );
}
