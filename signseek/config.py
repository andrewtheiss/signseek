"""Runtime configuration for SignSeek."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    data_dir: Path
    sample_media_dir: Path
    uploads_dir: Path
    clips_dir: Path
    library_path: Path
    telemetry_path: Path
    sign_speak_api_key: str | None
    sign_speak_base_url: str
    default_model: str
    query_model: str
    max_inline_bytes: int
    poll_interval_sec: float
    poll_timeout_sec: float

    @property
    def live_api_configured(self) -> bool:
        return bool(self.sign_speak_api_key and self.sign_speak_api_key.strip())


def load_settings(base_dir: Path | None = None) -> Settings:
    root = base_dir or Path(__file__).resolve().parent.parent
    data_dir = Path(os.getenv("SIGNSEEK_DATA_DIR", str(root / "data")))
    uploads_dir = data_dir / "uploads"
    clips_dir = data_dir / "clips"
    for d in (data_dir, uploads_dir, clips_dir):
        d.mkdir(parents=True, exist_ok=True)

    return Settings(
        base_dir=root,
        data_dir=data_dir,
        sample_media_dir=root / "sample_media",
        uploads_dir=uploads_dir,
        clips_dir=clips_dir,
        library_path=data_dir / "library.json",
        telemetry_path=data_dir / "api_telemetry.jsonl",
        sign_speak_api_key=os.getenv("SIGN_SPEAK_API_KEY") or None,
        sign_speak_base_url=os.getenv("SIGN_SPEAK_BASE_URL", "https://api.sign-speak.com/v1").rstrip("/"),
        default_model=os.getenv("SIGN_SPEAK_MODEL", "iris.5.gaze"),
        query_model=os.getenv("SIGN_SPEAK_QUERY_MODEL", "iris.5.glance"),
        max_inline_bytes=int(os.getenv("SIGN_SPEAK_MAX_INLINE_BYTES", str(20 * 1024 * 1024))),
        poll_interval_sec=float(os.getenv("SIGN_SPEAK_POLL_INTERVAL_SEC", "1.5")),
        poll_timeout_sec=float(os.getenv("SIGN_SPEAK_POLL_TIMEOUT_SEC", "300.0")),
    )
