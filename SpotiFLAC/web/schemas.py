from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


SUPPORTED_PROVIDERS = [
    "tidal",
    "qobuz",
    "amazon",
    "deezer",
    "apple",
    "soundcloud",
    "youtube",
    "pandora",
    "joox",
    "netease",
    "migu",
    "kuwo",
    "flacdownloader",
]


class DownloadOptionsPayload(BaseModel):
    services: list[str] = Field(default_factory=lambda: ["tidal"])
    quality: str = "LOSSLESS"
    filename_format: str = "{title} - {artist}"
    use_track_numbers: bool = False
    use_album_track_numbers: bool = False
    use_artist_subfolders: bool = False
    use_album_subfolders: bool = False
    first_artist_only: bool = False
    allow_fallback: bool = True
    embed_lyrics: bool = True
    lyrics_providers: list[str] = Field(default_factory=lambda: ["spotify", "apple", "musixmatch", "amazon", "lrclib"])
    enrich_metadata: bool = True
    enrich_providers: list[str] = Field(default_factory=lambda: ["deezer", "apple", "qobuz", "tidal", "soundcloud"])
    track_max_retries: int = Field(default=0, ge=0, le=5)
    timeout_s: int | None = Field(default=None, ge=30, le=3600)
    include_featuring: bool = False

    @field_validator("services")
    @classmethod
    def validate_services(cls, services: list[str]) -> list[str]:
        normalized = []
        for service in services or ["tidal"]:
            value = service.strip().lower()
            if value not in SUPPORTED_PROVIDERS:
                raise ValueError(f"unsupported provider: {service}")
            if value not in normalized:
                normalized.append(value)
        return normalized or ["tidal"]


class MetadataRequest(BaseModel):
    url: str = Field(min_length=3, max_length=2048)
    include_featuring: bool = False


class TrackPayload(BaseModel):
    id: str
    title: str
    artists: str
    album: str
    duration_ms: int = 0
    cover_url: str = ""
    external_url: str = ""
    isrc: str = ""
    release_date: str = ""
    explicit: bool = False


class MetadataResponse(BaseModel):
    collection_name: str
    cover_url: str = ""
    source_type: str
    total_tracks: int
    tracks: list[TrackPayload]
    meta: dict[str, Any] = Field(default_factory=dict)


class SearchResponse(BaseModel):
    tracks: list[Any] = Field(default_factory=list)
    albums: list[Any] = Field(default_factory=list)
    artists: list[Any] = Field(default_factory=list)
    playlists: list[Any] = Field(default_factory=list)


class CreateJobRequest(BaseModel):
    url: str = Field(min_length=3, max_length=2048)
    selected_track_ids: list[str] | None = None
    options: DownloadOptionsPayload = Field(default_factory=DownloadOptionsPayload)
    captcha_token: str = ""
    client_session_id: str = Field(default="", max_length=128)


class CreateJobResponse(BaseModel):
    job_id: str
    job_token: str
    status: str
    total_tracks: int


class JobFile(BaseModel):
    name: str
    size_bytes: int


class JobTrackStatus(BaseModel):
    id: str
    title: str
    artists: str = ""
    album: str = ""
    status: str = "queued"
    downloaded_bytes: int = 0
    total_size_bytes: int = 0
    progress_percent: float = 0.0
    speed_bytes_per_second: int = 0
    error: str = ""
    file_available: bool = False
    file_name: str = ""
    file_size_bytes: int = 0


class JobStatusResponse(BaseModel):
    id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    url: str
    collection_name: str = ""
    total_tracks: int = 0
    completed: int = 0
    failed: int = 0
    skipped: int = 0
    error: str = ""
    created_at: str
    updated_at: str
    expires_at: str
    zip_available: bool = False
    zip_size_bytes: int = 0
    files_deleted: bool = False
    progress: dict[str, Any] = Field(default_factory=dict)
    files: list[JobFile] = Field(default_factory=list)
    tracks: list[JobTrackStatus] = Field(default_factory=list)


class TokenPayload(BaseModel):
    token: str
