import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { Download, Loader2, Music2, ShieldCheck, Trash2, XCircle } from "lucide-react";
import { cancelJob, createJob, deleteJobFiles, downloadUrl, eventsUrl, fetchMetadata, getJob, getPublicConfig, trackDownloadUrl } from "./api";
import type { JobRecord, JobStatus, MetadataResponse, PublicConfig } from "./types";
import "./styles.css";

const SESSION_KEY = "spotiflac-web-session";
const JOBS_KEY = "spotiflac-web-jobs";

function getSessionId() {
  let value = localStorage.getItem(SESSION_KEY);
  if (!value) {
    value = crypto.randomUUID();
    localStorage.setItem(SESSION_KEY, value);
  }
  return value;
}

function loadJobs(): JobRecord[] {
  try {
    return JSON.parse(localStorage.getItem(JOBS_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveJobs(jobs: JobRecord[]) {
  localStorage.setItem(JOBS_KEY, JSON.stringify(jobs.slice(0, 10)));
}

function formatDuration(ms: number) {
  const total = Math.round(ms / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = `${total % 60}`.padStart(2, "0");
  return `${minutes}:${seconds}`;
}

function formatBytes(bytes: number) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

function formatTrackAmount(downloaded: number, total: number) {
  if (total > 0) return `${formatBytes(downloaded)} / ${formatBytes(total)}`;
  return downloaded > 0 ? formatBytes(downloaded) : "Not started";
}

function statusClass(status: string) {
  return `track-status ${status.replace(/[^a-z0-9_-]/gi, "").toLowerCase() || "queued"}`;
}

function App() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [url, setUrl] = useState("");
  const [services, setServices] = useState(["tidal", "qobuz", "amazon"]);
  const [quality, setQuality] = useState("LOSSLESS");
  const [metadata, setMetadata] = useState<MetadataResponse | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [job, setJob] = useState<JobRecord | null>(null);
  const [status, setStatus] = useState<JobStatus | null>(null);
  const [jobs, setJobs] = useState<JobRecord[]>(loadJobs);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [events, setEvents] = useState<string[]>([]);
  const sessionId = useMemo(getSessionId, []);

  useEffect(() => {
    getPublicConfig().then(setConfig).catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!job) return;
    let closed = false;
    getJob(job.jobId, job.jobToken).then((next) => !closed && setStatus(next)).catch((err) => setError(err.message));
    const source = new EventSource(eventsUrl(job.jobId, job.jobToken));
    const onMessage = (event: MessageEvent) => {
      const data = JSON.parse(event.data || "{}");
      setEvents((prev) => [`${event.type}: ${data.message || data.status || "updated"}`, ...prev].slice(0, 12));
      getJob(job.jobId, job.jobToken).then((next) => !closed && setStatus(next)).catch(() => undefined);
    };
    ["queued", "running", "progress", "completed", "failed", "cancelled", "files_deleted", "heartbeat"].forEach((name) => {
      source.addEventListener(name, onMessage);
    });
    source.onerror = () => source.close();
    return () => {
      closed = true;
      source.close();
    };
  }, [job]);

  async function onFetchMetadata() {
    setError("");
    setLoading(true);
    setMetadata(null);
    setStatus(null);
    try {
      const result = await fetchMetadata(url.trim());
      setMetadata(result);
      setSelected(new Set(result.tracks.map((track) => track.id)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch metadata");
    } finally {
      setLoading(false);
    }
  }

  async function onCreateJob() {
    if (!metadata) return;
    setError("");
    setLoading(true);
    try {
      const result = await createJob({
        url,
        selected_track_ids: Array.from(selected),
        services,
        quality,
        client_session_id: sessionId,
      });
      const record = { jobId: result.job_id, jobToken: result.job_token, collectionName: metadata.collection_name };
      const nextJobs = [record, ...jobs.filter((item) => item.jobId !== record.jobId)];
      setJobs(nextJobs);
      saveJobs(nextJobs);
      setJob(record);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create job");
    } finally {
      setLoading(false);
    }
  }

  function toggleProvider(provider: string) {
    setServices((prev) => (prev.includes(provider) ? prev.filter((item) => item !== provider) : [...prev, provider]));
  }

  const selectedCount = selected.size;
  const canStart = Boolean(metadata && selectedCount > 0 && services.length > 0 && !loading);

  return (
    <main className="shell">
      <section className="hero">
        <div>
          <div className="eyebrow"><Music2 size={16} /> SpotiFLAC Web</div>
          <h1>Download lossless music from a browser.</h1>
          <p>Paste a supported music URL, choose providers, start a server job, then save the finished ZIP to your device.</p>
        </div>
        <div className="status-pill"><ShieldCheck size={16} /> Anonymous jobs, token protected</div>
      </section>

      {error && <div className="alert"><XCircle size={18} /> {error}</div>}

      <section className="panel">
        <label className="label" htmlFor="url">Music URL</label>
        <div className="url-row">
          <input id="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://open.spotify.com/album/..." />
          <button onClick={onFetchMetadata} disabled={!url || loading}>{loading ? <Loader2 className="spin" size={18} /> : "Fetch"}</button>
        </div>
        {config && (
          <p className="hint">
            Public limit: {config.max_tracks_per_job} tracks per job, {config.max_jobs_per_ip_per_day} jobs per IP per day.
          </p>
        )}
      </section>

      {metadata && (
        <section className="grid">
          <div className="panel">
            <div className="collection">
              {metadata.cover_url && <img src={metadata.cover_url} alt="" />}
              <div>
                <p className="eyebrow">{metadata.source_type}</p>
                <h2>{metadata.collection_name}</h2>
                <p>{metadata.total_tracks} tracks found, {selectedCount} selected.</p>
              </div>
            </div>

            <div className="provider-list">
              {(config?.providers || ["tidal", "qobuz", "amazon", "deezer", "apple"]).map((provider) => (
                <button key={provider} className={services.includes(provider) ? "chip active" : "chip"} onClick={() => toggleProvider(provider)}>
                  {provider}
                </button>
              ))}
            </div>

            <label className="label" htmlFor="quality">Quality</label>
            <select id="quality" value={quality} onChange={(event) => setQuality(event.target.value)}>
              <option value="LOSSLESS">LOSSLESS</option>
              <option value="HI_RES_LOSSLESS">HI_RES_LOSSLESS</option>
              <option value="HIGH">HIGH</option>
              <option value="LOW">LOW</option>
            </select>

            <div className="actions">
              <button onClick={() => setSelected(new Set(metadata.tracks.map((track) => track.id)))}>Select all</button>
              <button onClick={() => setSelected(new Set())}>Clear</button>
              <button className="primary" onClick={onCreateJob} disabled={!canStart}>
                Start ZIP job
              </button>
            </div>
          </div>

          <div className="panel track-panel">
            {metadata.tracks.map((track) => (
              <label className="track" key={track.id}>
                <input
                  type="checkbox"
                  checked={selected.has(track.id)}
                  onChange={(event) => {
                    const next = new Set(selected);
                    if (event.target.checked) next.add(track.id);
                    else next.delete(track.id);
                    setSelected(next);
                  }}
                />
                {track.cover_url && <img src={track.cover_url} alt="" />}
                <span>
                  <strong>{track.title}</strong>
                  <small>{track.artists} · {track.album}</small>
                </span>
                <em>{formatDuration(track.duration_ms)}</em>
              </label>
            ))}
          </div>
        </section>
      )}

      {status && job && (
        <section className="panel">
          <div className="job-head">
            <div>
              <p className="eyebrow">Job {status.status}</p>
              <h2>{status.collection_name || job.collectionName}</h2>
              <p>{status.completed} completed, {status.failed} failed, {status.skipped} skipped of {status.total_tracks}.</p>
            </div>
            <div className="actions">
              {status.status === "running" || status.status === "queued" ? (
                <button onClick={() => cancelJob(job.jobId, job.jobToken).then(setStatus)}>Cancel</button>
              ) : null}
              {status.zip_available && !status.files_deleted && (
                <a className="button primary" href={downloadUrl(job.jobId, job.jobToken)}>
                  <Download size={18} /> Download ZIP ({formatBytes(status.zip_size_bytes)})
                </a>
              )}
              {!status.files_deleted && (
                <button onClick={() => deleteJobFiles(job.jobId, job.jobToken).then(setStatus)}>
                  <Trash2 size={18} /> Delete server files
                </button>
              )}
            </div>
          </div>
          <div className="track-status-list">
            {(status.tracks || []).map((track) => (
              <div className="track-status-row" key={track.id}>
                <div className="track-status-main">
                  <strong>{track.title}</strong>
                  <small>{track.artists}{track.album ? ` - ${track.album}` : ""}</small>
                  <div className="meter" aria-label={`${track.title} progress`}>
                    <span style={{ width: `${Math.max(0, Math.min(track.progress_percent, 100))}%` }} />
                  </div>
                </div>
                <div className="track-status-meta">
                  <span className={statusClass(track.status)}>{track.status}</span>
                  <small>{formatTrackAmount(track.downloaded_bytes, track.total_size_bytes)}</small>
                  {track.speed_bytes_per_second > 0 && <small>{formatBytes(track.speed_bytes_per_second)}/s</small>}
                  {track.error && <small className="track-error">{track.error}</small>}
                </div>
                <div className="track-status-action">
                  {track.file_available && !status.files_deleted ? (
                    <a className="button compact" href={trackDownloadUrl(job.jobId, track.id, job.jobToken)}>
                      <Download size={16} /> Song
                    </a>
                  ) : (
                    <span>Waiting</span>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="event-log">
            {events.map((event, index) => <p key={`${event}-${index}`}>{event}</p>)}
          </div>
        </section>
      )}

      {jobs.length > 0 && (
        <section className="panel">
          <h2>Recent jobs</h2>
          <div className="recent">
            {jobs.map((item) => (
              <button key={item.jobId} onClick={() => setJob(item)}>{item.collectionName || item.jobId}</button>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
