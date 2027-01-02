import { useEffect, useMemo, useRef, useState } from "react";
import { cancelAnalysis, deleteAnalysis, fetchAnalysisJob, fetchAnalysisJobs } from "../api";
import { Icon } from "../components/Icon";
import { JobDetail } from "../components/JobDetail";
import { JobList } from "../components/JobList";
import { STATUS_LABEL, active } from "../components/JobStatus";
import { SelectAllBox } from "../components/LogTableParts";
import { ConfirmDialog } from "../components/Modal";
import { Pagination } from "../components/Pagination";
import { ResultDetailSkeleton, ResultsSkeleton } from "../components/Skeleton";
import { StateView } from "../components/StateView";
import { useRowDeletion } from "../hooks/useRowDeletion";
import type { AnalysisJob } from "../types";

const PAGE_SIZE = 25;

/** #/results/<job-id> shows that result; #/results shows the list. */
function jobIdFromHash(): string | null {
  const match = window.location.hash.match(/^#\/results\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
}

function showList(): void {
  window.location.hash = "#/results";
}

/** Every analyzed video, and the result of the one that is open. */
export default function Results() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false); // the last list request failed
  const [reloadKey, setReloadKey] = useState(0);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState(jobIdFromHash);
  const [detail, setDetail] = useState<AnalysisJob | null>(null);
  const [detailFailed, setDetailFailed] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AnalysisJob[] | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [errorView, setErrorView] = useState<string | null>(null); // where the last action was: a job id, or null for the list
  const listScroll = useRef(0);

  const deletion = useRowDeletion({
    ids: jobs.filter((j) => !active(j)).map((j) => j.id), // a running job must be cancelled first
    noun: "results",
    deleteRow: deleteAnalysis,
    onDeleted: (ids) => {
      setJobs((prev) => prev.filter((j) => !ids.has(j.id)));
      if (openId && ids.has(openId)) showList();
    },
  });
  const error = errorView === openId ? (cancelError ?? deletion.error) : null;

  useEffect(() => {
    const tick = () => {
      fetchAnalysisJobs()
        .then((j) => {
          setJobs(j);
          setLoaded(true);
          setLoadFailed(false);
        })
        .catch(() => setLoadFailed(true));
    };
    tick();
    const timer = window.setInterval(tick, 3000);
    return () => window.clearInterval(timer);
  }, [reloadKey]);

  useEffect(() => {
    const onHash = (e: HashChangeEvent) => {
      if (/#\/results$/.test(e.oldURL)) listScroll.current = window.scrollY;
      setOpenId(jobIdFromHash());
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // A result opens at its top; going back returns to the same place in the list.
  useEffect(() => {
    if (/^#\/results/.test(window.location.hash)) window.scrollTo(0, openId ? 0 : listScroll.current);
  }, [openId]);

  const running = detail !== null && active(detail);
  useEffect(() => {
    if (!openId) {
      setDetail(null);
      setDetailFailed(false);
      return;
    }
    let stale = false;
    const load = () =>
      fetchAnalysisJob(openId)
        .then((job) => {
          if (stale) return;
          setDetail(job);
          setDetailFailed(false);
        })
        .catch(() => !stale && setDetailFailed(true));
    void load();
    const timer = running ? window.setInterval(load, 3000) : undefined;
    return () => {
      stale = true;
      window.clearInterval(timer);
    };
  }, [openId, running, reloadKey]);

  async function doCancel(job: AnalysisJob): Promise<void> {
    try {
      const updated = await cancelAnalysis(job.id);
      setDetail((prev) => (prev?.id === job.id ? { ...prev, ...updated } : prev));
      setCancelError(null);
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setCancelError(err instanceof Error ? err.message : "Could not cancel this job");
    }
  }

  const matches = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return jobs.filter(
      (j) => (status === "all" || j.status === status) && (!needle || j.filename.toLowerCase().includes(needle)),
    );
  }, [jobs, search, status]);
  const currentPage = Math.min(page, Math.max(1, Math.ceil(matches.length / PAGE_SIZE)));
  const visible = matches.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
  const selectedCount = deletion.selected.size;
  const statuses = Object.keys(STATUS_LABEL).filter((s) => s === status || jobs.some((j) => j.status === s));

  const dialogs = (
    <>
      {cancelTarget && (
        <ConfirmDialog
          title="Cancel this analysis?"
          message={`Processing of ${cancelTarget.filename} will stop and any partial results will be discarded.`}
          confirmLabel="Cancel analysis"
          onConfirm={() => {
            const job = cancelTarget;
            setCancelTarget(null);
            setErrorView(openId);
            void doCancel(job);
          }}
          onClose={() => setCancelTarget(null)}
        />
      )}
      {deleteTarget && (
        <ConfirmDialog
          title={deleteTarget.length === 1 ? "Delete this result?" : `Delete ${deleteTarget.length} results?`}
          message={`${
            deleteTarget.length === 1 ? deleteTarget[0].filename : `${deleteTarget.length} results`
          }: the annotated video, the detections and their history will be permanently deleted. This cannot be undone.`}
          confirmLabel="Delete permanently"
          onConfirm={() => {
            const ids = deleteTarget.map((j) => j.id);
            setDeleteTarget(null);
            setErrorView(openId);
            setCancelError(null);
            void deletion.remove(ids);
          }}
          onClose={() => setDeleteTarget(null)}
        />
      )}
    </>
  );
  const errorLine = error && (
    <p className="error" role="alert">
      {error}
    </p>
  );
  const retry = (
    <button
      type="button"
      className="secondary-btn"
      onClick={() => {
        setLoadFailed(false);
        setDetailFailed(false);
        setReloadKey((k) => k + 1);
      }}
    >
      <Icon name="refresh" size={16} />
      Try again
    </button>
  );

  if (openId) {
    return (
      <section className="events-panel logs-page">
        {errorLine}
        {detail?.id === openId ? (
          <JobDetail key={openId} job={detail} onCancel={setCancelTarget} onDelete={(job) => setDeleteTarget([job])} />
        ) : detailFailed ? (
          <StateView
            kind="error"
            title="Couldn't open this result"
            description="It may have been deleted, or the server is not running."
            action={
              <>
                {retry}
                <button type="button" className="secondary-btn" onClick={showList}>
                  All results
                </button>
              </>
            }
          />
        ) : (
          <ResultDetailSkeleton />
        )}
        {dialogs}
      </section>
    );
  }

  return (
    <section className="events-panel logs-page">
      <div className="logs-head results-head">
        <div>
          <h2>Analysis Results</h2>
          <span className="log-subtitle">Open a video to replay it and see what was detected</span>
        </div>
        {selectedCount > 0 ? (
          <span className="events-actions">
            <span className="logs-selected">{selectedCount} selected</span>
            <button type="button" className="secondary-btn" onClick={() => deletion.setSelected(new Set())}>
              Clear
            </button>
            <button
              type="button"
              className="danger-btn"
              disabled={deletion.deleting}
              onClick={() => setDeleteTarget(jobs.filter((j) => deletion.selected.has(j.id)))}
            >
              <Icon name="trash" size={16} />
              {deletion.deleting ? "Deleting…" : "Delete selected"}
            </button>
          </span>
        ) : (
          jobs.length > 0 && (
            <button type="button" onClick={() => (window.location.hash = "#/analysis")}>
              <Icon name="upload" size={16} />
              Analyze a video
            </button>
          )
        )}
      </div>
      {errorLine}
      {loaded && loadFailed && (
        <p className="state-stale" role="status">
          <Icon name="info" size={16} />
          Couldn't refresh the list. Showing the last loaded results.
        </p>
      )}

      {!loaded && loadFailed ? (
        <StateView
          kind="error"
          title="Couldn't load analysis results"
          description="Check that the server is running, then try again."
          action={retry}
        />
      ) : !loaded ? (
        <ResultsSkeleton />
      ) : jobs.length === 0 ? (
        <StateView
          kind="empty"
          bare
          icon="film"
          title="No analysis results yet"
          description="Results appear here after you upload a recording on the Video Analysis page and it finishes processing."
          action={
            <button type="button" className="secondary-btn" onClick={() => (window.location.hash = "#/analysis")}>
              <Icon name="upload" size={16} />
              Analyze a video
            </button>
          }
        />
      ) : (
        <>
          <div className="results-bar">
            <label className="results-all">
              <SelectAllBox
                ids={visible.filter((j) => !active(j)).map((j) => j.id)}
                label="Select all finished results on this page"
                selected={deletion.selected}
                onSelect={deletion.setSelected}
              />
              {matches.length} {matches.length === 1 ? "video" : "videos"}
            </label>
            <span className="results-search">
              <Icon name="search" size={16} />
              <input
                type="search"
                aria-label="Search by filename"
                placeholder="Search by filename"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
              />
            </span>
            <select
              aria-label="Status"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setPage(1);
              }}
            >
              <option value="all">All statuses</option>
              {statuses.map((value) => (
                <option key={value} value={value}>
                  {STATUS_LABEL[value]}
                </option>
              ))}
            </select>
          </div>
          {matches.length === 0 ? (
            <StateView
              kind="no-results"
              title="No results match your filters"
              description="Try a different status or search term."
              action={
                <button
                  type="button"
                  className="secondary-btn"
                  onClick={() => {
                    setSearch("");
                    setStatus("all");
                  }}
                >
                  <Icon name="eraser" size={16} />
                  Clear filters
                </button>
              }
            />
          ) : (
            <JobList
              jobs={visible}
              onCancel={setCancelTarget}
              manage={{
                selected: deletion.selected,
                onSelect: deletion.setSelected,
                onDelete: (job) => setDeleteTarget([job]),
              }}
            />
          )}
          {matches.length > PAGE_SIZE && (
            <Pagination label="Result pages" page={currentPage} pageSize={PAGE_SIZE} total={matches.length} onPage={setPage} />
          )}
        </>
      )}
      {dialogs}
    </section>
  );
}
