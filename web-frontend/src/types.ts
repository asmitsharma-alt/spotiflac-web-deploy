export type Track = {
  id: string;
  title: string;
  artists: string;
  album: string;
  duration_ms: number;
  cover_url: string;
  external_url: string;
  isrc: string;
  release_date: string;
  explicit: boolean;
};

export type MetadataResponse = {
  collection_name: string;
  cover_url: string;
  source_type: string;
  total_tracks: number;
  tracks: Track[];
  meta: Record<string, unknown>;
};

export type PublicConfig = {
  max_tracks_per_job: number;
  max_active_jobs_per_ip: number;
  max_jobs_per_ip_per_day: number;
  job_ttl_hours: number;
  turnstile_required: boolean;
  providers: string[];
};

export type JobStatus = {
  id: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  url: string;
  collection_name: string;
  total_tracks: number;
  completed: number;
  failed: number;
  skipped: number;
  error: string;
  created_at: string;
  updated_at: string;
  expires_at: string;
  zip_available: boolean;
  zip_size_bytes: number;
  files_deleted: boolean;
  progress: {
    queue?: Array<{ id: string; track_name: string; artist_name: string; status: string; progress: number; total_size: number; speed: number }>;
  };
  files: Array<{ name: string; size_bytes: number }>;
  tracks: Array<{
    id: string;
    title: string;
    artists: string;
    album: string;
    status: string;
    downloaded_bytes: number;
    total_size_bytes: number;
    progress_percent: number;
    speed_bytes_per_second: number;
    error: string;
    file_available: boolean;
    file_name: string;
    file_size_bytes: number;
  }>;
};

export type JobRecord = {
  jobId: string;
  jobToken: string;
  collectionName: string;
};
