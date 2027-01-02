export type Page = "dashboard" | "live" | "logs" | "analysis" | "results";

// Hash routes so back/forward, refresh and bookmarks keep the current page.
// Results also takes a job id: #/results/<id>.
/** null when the address names no page: the caller picks the home page for the account. */
export function pageFromHash(): Page | null {
  const name = window.location.hash.replace(/^#\//, "").split("/")[0];
  return name === "dashboard" || name === "live" || name === "logs" || name === "analysis" || name === "results" ? name : null;
}
