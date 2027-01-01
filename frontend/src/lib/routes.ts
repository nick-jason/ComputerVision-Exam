export type Page = "live" | "logs" | "analysis" | "results";
// Hash routes so back/forward, refresh and bookmarks keep the current page.
export const pageFromHash = (): Page =>
  window.location.hash === "#/logs"
    ? "logs"
    : window.location.hash === "#/analysis"
      ? "analysis"
      : window.location.hash.startsWith("#/results")
        ? "results"
        : "live";
