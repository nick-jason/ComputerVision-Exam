import { useEffect, useState } from "react";
import {
  cancelAnalysis,
  deleteAnalysis,
  fetchAnalysisJob,
  fetchAnalysisJobs,
  uploadAnalysis,
} from "../api";
import { ConfirmDialog } from "../components/Modal";
import { JobDetail, StatusBadge, active, when } from "../components/JobDetail";
import type { AnalysisJob } from "../types";

export default function Analysis() {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [selected, setSelected] = useState<AnalysisJob | null>(null);
  const [uploading, setUploading] = useState(false);
  const [pct, setPct] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<AnalysisJob | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AnalysisJob | null>(null);

  const selectedId = selected?.id;
  const selectedActive = selected ? active(selected) : false;

  useEffect(() => {
    const tick = () => {
      fetchAnalysisJobs()
        .then(setJobs)
        .catch(() => undefined);
      if (selectedId && selectedActive) {
        fetchAnalysisJob(selectedId)
          .then(setSelected)
          .catch(() => undefined);
      }
    };
    tick();
    const timer = window.setInterval(tick, 2000);
    return () => window.clearInterval(timer);
  }, [selectedId, selectedActive]);

  async function handleUpload(file: File | undefined): Promise<void> {
    if (!file || uploading) return;
    setUploading(true);
    setPct(0);
    setError(null);
    try {
      const job = await uploadAnalysis(file, (p) => setPct(p));
      setSelected(job);
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unggahan gagal");
    } finally {
      setUploading(false);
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

  async function doDelete(job: AnalysisJob): Promise<void> {
    try {
      await deleteAnalysis(job.id);
      if (selected?.id === job.id) setSelected(null);
      setJobs(await fetchAnalysisJobs());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Tidak dapat menghapus analisis ini");
    }
  }

  return (
    <section className="events-panel logs-page">
      <div className="events-head">
        <div>
          <h2>Analisis Video</h2>
          <span className="log-subtitle">
            Unggah rekaman — diproses di server, video beranotasi disimpan untuk ditonton ulang, hasil masuk ke log
          </span>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      <div
        className={dragOver ? "dropzone active" : "dropzone"}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          void handleUpload(e.dataTransfer.files?.[0]);
        }}
      >
        <p>Seret dan letakkan video (MP4/WebM/MOV, maks. 500 MB / 10 menit)</p>
        <label className="upload-btn">
          Pilih video
          <input
            className="visually-hidden"
            type="file"
            accept="video/*,.mp4,.webm,.mov,.mkv,.avi"
            disabled={uploading}
            onChange={(e) => {
              void handleUpload(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
        {uploading && (
          <>
            <div
              className="progress"
              role="progressbar"
              aria-label="Upload progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={pct}
            >
              <div className="progress-fill" style={{ width: `${pct}%` }} />
            </div>
            <p className="muted small">Mengunggah… {pct}%</p>
          </>
        )}
      </div>

      {selected && (
        <JobDetail job={selected} onCancel={setCancelTarget} onDelete={setDeleteTarget} />
      )}

      <h3 className="jobs-title">Pekerjaan analisis Anda</h3>
      {jobs.length === 0 ? (
        <p className="muted">Belum ada pekerjaan analisis. Unggah video di atas untuk menganalisisnya.</p>
      ) : (
        <ul className="events-list">
          {jobs.map((job) => (
            <li key={job.id}>
              <span>
                <strong>{job.filename}</strong>{" "}
                <span className="muted small">
                  {when(job.created_at)} · {job.progress}%
                </span>
              </span>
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
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => {
                    fetchAnalysisJob(job.id)
                      .then(setSelected)
                      .catch(() => setError("Tidak dapat memuat pekerjaan ini"));
                  }}
                >
                  Lihat
                </button>
              </span>
            </li>
          ))}
        </ul>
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
          title="Hapus analisis ini?"
          message={`${deleteTarget.filename}: hasil, kejadian di riwayat, dan video beranotasi akan dihapus permanen. Tindakan ini tidak dapat dibatalkan.`}
          confirmLabel="Hapus permanen"
          onConfirm={() => {
            const job = deleteTarget;
            setDeleteTarget(null);
            void doDelete(job);
          }}
          onClose={() => setDeleteTarget(null)}
        />
      )}
    </section>
  );
}
