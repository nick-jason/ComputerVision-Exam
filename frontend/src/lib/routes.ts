export type Page = "dashboard" | "live" | "logs" | "analysis" | "results";

// Hash routes so back/forward, refresh and bookmarks keep the current page.
// Results also takes a job id: #/results/<id>.
export function pageFromHash(): Page {
  const name = window.location.hash.replace(/^#\//, "").split("/")[0];
  return name === "dashboard" || name === "logs" || name === "analysis" || name === "results" ? name : "live";
}
