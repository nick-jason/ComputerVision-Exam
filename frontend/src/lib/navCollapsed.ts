const KEY = "lcv-nav-collapsed";

/** Whether the desktop sidebar is collapsed to the icon rail. */
export function readNavCollapsed(): boolean {
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

export function saveNavCollapsed(collapsed: boolean): void {
  try {
    window.localStorage.setItem(KEY, collapsed ? "1" : "0");
  } catch {
    // Non-fatal: collapse still works for this session.
  }
}
