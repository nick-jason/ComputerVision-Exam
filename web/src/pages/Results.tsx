import { useEffect, useMemo, useState } from "react";
import {
  cancelAnalysis,
  deleteAnalysis,
  fetchAnalysisJob,
  fetchAnalysisJobs,
} from "../api";
import { ConfirmDialog } from "../components/Modal";
import { JobDetail, STATUS_ID, StatusBadge, active, when } from "../components/JobDetail";
import type { AnalysisJob } from "../types";

export default function Results() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [selected, setSelected] = useState<AnalysisJob | null>(null);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<null | { kind: "one"; job: AnalysisJob } | { kind: "many" }>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const selectedId = selected?.id;
  const selectedActive = selected ? active(selected) : false;

  useEffect(() => {
    const tick = () => {
      fetchAnalysisJobs()
        .then((j) => {
          setJobs(j);
          setLoaded(true);
        })
        .catch(() => setError("Tidak dapat memuat analisis"));
      if (selectedId && selectedActive) {
        fetchAnalysisJob(selectedId)
          .then(setSelected)
          .catch(() => undefined);
      }
    };
    tick();
    const timer = window.setInterval(tick, 3000);
    return () => window.clearInterval(timer);
  }, [selectedId, selectedActive]);

  const visible = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return jobs.filter(
      (j) =>
        (status === "all" || j.status === status) &&
        (!needle || j.filename.toLowerCase().includes(needle)),
    );
  }, [jobs, search, status]);

  // Only finished jobs can be deleted; running ones must be cancelled first.
  const deletable = visible.filter((j) => !active(j)).map((j) => j.id);
  const selectedIds = deletable.filter((id) => checked.has(id));
  const allChecked = deletable.length > 0 && selectedIds.length === deletable.length;

  const toggle = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () => setChecked(allChecked ? new Set() : new Set(deletable));

  async function doDelete(): Promise<void> {
    const target = deleteTarget;
    setDeleteTarget(null);
    if (!target) return;
    const ids = target.kind === "one" ? [target.job.id] : selectedIds;
    setBusy(true);
    try {
      const results = await Promise.allSettled(ids.map((id) => deleteAnalysis(id)));
      const failed = results.filter((r) => r.status === "rejected").length;
      setError(failed ? `${failed} dari ${ids.length} analisis tidak dapat dihapus.` : null);
      if (selected && ids.includes(selected.id)) setSelected(null);
      setChecked(new Set());
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Tidak dapat menghapus");
    } finally {
      setBusy(false);
    }
  }

  async function doCancel(job: AnalysisJob): Promise<void> {
    try {
      const updated = await cancelAnalysis(job.id);
      if (selected?.id === job.id) setSelected(updated);
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Tidak dapat membatalkan pekerjaan ini");
    }
  }

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const j of jobs) c[j.status] = (c[j.status] ?? 0) + 1;
    return c;
  }, [jobs]);

  async function open(job: AnalysisJob): Promise<void> {
    try {
      setSelected(await fetchAnalysisJob(job.id));
      setError(null);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch {
      setError("Tidak dapat memuat pekerjaan ini");
    }
  }

  return (
    <section className="events-panel logs-page">
      <div className="events-head">
        <div>
          <h2>Hasil Analisis</h2>
          <span className="log-subtitle">
            {jobs.length} pekerjaan · {counts.done ?? 0} selesai
            {counts.failed ? ` · ${counts.failed} gagal` : ""}
            {counts.cancelled ? ` · ${counts.cancelled} dibatalkan` : ""}
          </span>
        </div>
        <a className="link-btn" href="#/analysis">
          Analisis baru →
        </a>
      </div>
      {error && <p className="error">{error}</p>}

      <div className="log-toolbar">
        <label>
          Cari nama file
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="mis. kelas-a.mp4"
          />
        </label>
        <label>
          Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="all">Semua status</option>
            {Object.entries(STATUS_ID).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {selected && (
        <JobDetail
          job={selected}
          onCancel={setCancelTarget}
          onDelete={(job) => setDeleteTarget({ kind: "one", job })}
        />
      )}

      {!loaded ? (
        <p className="muted">Memuat…</p>
      ) : visible.length === 0 ? (
        <p className="muted">
          {jobs.length === 0
            ? "Belum ada pekerjaan analisis. Mulai dari halaman Analisis Video."
            : "Tidak ada pekerjaan yang cocok dengan filter saat ini."}
        </p>
      ) : (
        <>
          <div className={selectedIds.length > 0 ? "bulk-bar active" : "bulk-bar"} aria-live="polite">
            <label>
              <input type="checkbox" checked={allChecked} onChange={toggleAll} />
              {selectedIds.length > 0 ? `${selectedIds.length} dipilih` : "Pilih semua yang selesai"}
            </label>
            {selectedIds.length > 0 && (
              <button
                type="button"
                className="danger-btn"
                disabled={busy}
                onClick={() => setDeleteTarget({ kind: "many" })}
              >
                {busy ? "Menghapus…" : `Hapus ${selectedIds.length} pilihan`}
              </button>
            )}
          </div>
          <ul className="events-list">
            {visible.map((job) => (
              <li key={job.id} className={checked.has(job.id) ? "result-item selected" : "result-item"}>
                {!active(job) && (
                  <input
                    type="checkbox"
                    checked={checked.has(job.id)}
                    onChange={() => toggle(job.id)}
                    aria-label={`Pilih ${job.filename}`}
                  />
                )}
                <button type="button" className="link-btn result-open" onClick={() => void open(job)}>
                  <strong>{job.filename}</strong>{" "}
                  <span className="muted small">
                    {when(job.created_at)} · {job.progress}%
                  </span>
                </button>
                <span className="event-links">
                  <StatusBadge status={job.status} />
                  {active(job) && (
                    <button
                      type="button"
                      className="link-btn delete-btn"
                      onClick={() => setCancelTarget(job)}
                    >
                      Batalkan
                    </button>
                  )}
                  {!active(job) && (
                    <button
                      type="button"
                      className="link-btn delete-btn"
                      onClick={() => setDeleteTarget({ kind: "one", job })}
                    >
                      Hapus
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}

      {cancelTarget && (
        <ConfirmDialog
          title="Batalkan analisis?"
          message={`Proses ${cancelTarget.filename} akan berhenti dan hasil parsial dibuang.`}
          confirmLabel="Batalkan analisis"
          onConfirm={() => {
            const job = cancelTarget;
            setCancelTarget(null);
            void doCancel(job);
          }}
          onClose={() => setCancelTarget(null)}
        />
      )}
      {deleteTarget && (
        <ConfirmDialog
          title={deleteTarget.kind === "one" ? "Hapus analisis ini?" : `Hapus ${selectedIds.length} analisis?`}
          message={`${
            deleteTarget.kind === "one" ? deleteTarget.job.filename : `${selectedIds.length} analisis`
          }: hasil, kejadian di riwayat, dan video beranotasi akan dihapus permanen. Tindakan ini tidak dapat dibatalkan.`}
          confirmLabel="Hapus permanen"
          onConfirm={() => void doDelete()}
          onClose={() => setDeleteTarget(null)}
        />
      )}
    </section>
  );
}
