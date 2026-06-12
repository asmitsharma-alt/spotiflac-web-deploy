from __future__ import annotations

from typing import Any

from ..downloader import DownloadOptions, SpotiflacDownloader
from ..core.models import TrackMetadata


def track_to_payload(track: TrackMetadata) -> dict[str, Any]:
    return {
        "id": track.id,
        "title": track.title,
        "artists": track.artists,
        "album": track.album,
        "duration_ms": track.duration_ms,
        "cover_url": track.cover_url,
        "external_url": track.external_url,
        "isrc": track.isrc,
        "release_date": track.release_date,
        "explicit": track.is_explicit,
    }


def resolve_metadata(url: str, include_featuring: bool = False) -> dict[str, Any]:
    opts = DownloadOptions(output_dir=".", include_featuring=include_featuring)
    downloader = SpotiflacDownloader(opts)
    collection_name, tracks, info = downloader._resolve_metadata(url)
    cover = tracks[0].cover_url if tracks else ""
    return {
        "collection_name": collection_name,
        "cover_url": cover,
        "source_type": info.get("type", "track"),
        "total_tracks": len(tracks),
        "tracks": [track_to_payload(track) for track in tracks],
        "raw_tracks": [track.model_dump() for track in tracks],
        "info": info,
    }


def search_spotify(query: str, kind: str | None = None, limit: int = 20) -> dict[str, Any]:
    from ..providers.spotify_metadata import SpotifyMetadataClient

    client = SpotifyMetadataClient()
    if kind:
        results = client.search_by_type(query, kind, limit=limit)
        key = "tracks" if kind == "track" else f"{kind}s"
        return {"tracks": [], "albums": [], "artists": [], "playlists": [], key: _serialize_search(results)}
    return {key: _serialize_search(value) for key, value in client.search(query, limit=limit).items()}


def _serialize_search(items: list[Any]) -> list[Any]:
    serialized = []
    for item in items:
        if hasattr(item, "model_dump"):
            serialized.append(track_to_payload(item))
        else:
            serialized.append(item)
    return serialized

