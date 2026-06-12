import type { JobStatus, MetadataResponse, PublicConfig } from "./types";

export const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || `Request failed: ${response.status}`);
  }
  return response.json() as Promise<T>;
}

export function getPublicConfig() {
  return request<PublicConfig>("/api/config/public");
}

export function fetchMetadata(url: string) {
  return request<MetadataResponse>("/api/metadata", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export function createJob(input: {
  url: string;
  selected_track_ids: string[];
  services: string[];
  quality: string;
  captcha_token?: string;
  client_session_id: string;
}) {
  return request<{ job_id: string; job_token: string; status: string; total_tracks: number }>("/api/jobs", {
    method: "POST",
    body: JSON.stringify({
      url: input.url,
      selected_track_ids: input.selected_track_ids,
      captcha_token: input.captcha_token || "",
      client_session_id: input.client_session_id,
      options: {
        services: input.services,
        quality: input.quality,
        filename_format: "{track}. {title} - {artist}",
        use_track_numbers: true,
        use_album_track_numbers: true,
        allow_fallback: true,
        embed_lyrics: true,
        enrich_metadata: true,
      },
    }),
  });
}

export function getJob(jobId: string, token: string) {
  return request<JobStatus>(`/api/jobs/${jobId}?token=${encodeURIComponent(token)}`);
}

export function cancelJob(jobId: string, token: string) {
  return request<JobStatus>(`/api/jobs/${jobId}/cancel`, {
    method: "POST",
    body: JSON.stringify({ token }),
  });
}

export function deleteJobFiles(jobId: string, token: string) {
  return request<JobStatus>(`/api/jobs/${jobId}/files`, {
    method: "DELETE",
    body: JSON.stringify({ token }),
  });
}

export function downloadUrl(jobId: string, token: string) {
  return `${API_BASE}/api/jobs/${jobId}/download?token=${encodeURIComponent(token)}`;
}

export function trackDownloadUrl(jobId: string, trackId: string, token: string) {
  return `${API_BASE}/api/jobs/${jobId}/tracks/${encodeURIComponent(trackId)}/download?token=${encodeURIComponent(token)}`;
}

export function eventsUrl(jobId: string, token: string) {
  return `${API_BASE}/api/jobs/${jobId}/events?token=${encodeURIComponent(token)}`;
}
