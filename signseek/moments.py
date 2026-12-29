"""Server-side persistence for user-saved ASL video moments (bookmarks + notes).

Saved moments live in a dedicated JSON file in the data directory (e.g.
``data/moments.json``), written atomically with a thread- and process-safe lock
so bookmarks survive reloads and can mark moments the AI transcript missed.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from pydantic import BaseModel, Field

from . import store as store_module
from .store import atomic_write_text

try:  # POSIX cross-process locking
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:  # Windows cross-process locking
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]


class SavedMoment(BaseModel):
    moment_id: str
    video_id: str
    start_sec: float = Field(ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    note: str = Field(min_length=1, max_length=2000)
    created_at: str


class MomentCreateRequest(BaseModel):
    video_id: str = Field(min_length=1, max_length=120)
    start_sec: float = Field(ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    note: str = Field(min_length=1, max_length=2000)


class MomentUpdateRequest(BaseModel):
    note: str = Field(min_length=1, max_length=2000)
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)


_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_LOCK_DEPTH = threading.local()


@contextmanager
def _moment_file_lock(path: Path) -> Iterator[None]:
    """Reentrant in-process + cross-process lock around JSON file updates."""
    shared_lock = getattr(store_module, "file_lock", None)
    if callable(shared_lock):
        with shared_lock(path):
            yield
        return

    resolved = str(path.resolve())
    with _LOCKS_GUARD:
        tlock = _THREAD_LOCKS.setdefault(resolved, threading.RLock())

    depths: dict[str, int] = getattr(_LOCK_DEPTH, "depths", None)
    if depths is None:
        depths = {}
        _LOCK_DEPTH.depths = depths

    with tlock:
        depth = depths.get(resolved, 0)
        depths[resolved] = depth + 1
        lock_fh = None
        locked = False
        try:
            if depth == 0:
                lock_path = path.parent / f".{path.name}.lock"
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                lock_fh = lock_path.open("a+b")
                if fcntl is not None:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                    locked = True
                elif msvcrt is not None:  # pragma: no cover - Windows
                    lock_fh.seek(0, os.SEEK_END)
                    if lock_fh.tell() == 0:
                        lock_fh.write(b"\0")
                        lock_fh.flush()
                    lock_fh.seek(0)
                    msvcrt.locking(lock_fh.fileno(), msvcrt.LK_LOCK, 1)
                    locked = True
            yield
        finally:
            depths[resolved] = depth
            if lock_fh is not None:
                try:
                    if locked:
                        if fcntl is not None:
                            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                        elif msvcrt is not None:  # pragma: no cover - Windows
                            lock_fh.seek(0)
                            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                finally:
                    lock_fh.close()


class MomentStore:
    """Atomic JSON store for user-saved moments in data/moments.json."""

    def __init__(self, moments_path: Path) -> None:
        self.moments_path = Path(moments_path)
        self.moments_path.parent.mkdir(parents=True, exist_ok=True)

    def _read_unlocked(self) -> list[SavedMoment]:
        if not self.moments_path.exists():
            return []
        text = self.moments_path.read_text(encoding="utf-8").strip()
        if not text:
            return []
        raw = json.loads(text)
        return [SavedMoment.model_validate(item) for item in raw]

    def _write_unlocked(self, moments: list[SavedMoment]) -> None:
        payload = [m.model_dump(mode="json") for m in moments]
        atomic_write_text(self.moments_path, json.dumps(payload, indent=2) + "\n")

    def load_all(self, video_id: str | None = None) -> list[SavedMoment]:
        with _moment_file_lock(self.moments_path):
            items = self._read_unlocked()
        if video_id:
            items = [m for m in items if m.video_id == video_id]
        items.sort(key=lambda m: (m.video_id, m.start_sec, m.created_at))
        return items

    def get(self, moment_id: str) -> SavedMoment | None:
        for item in self.load_all():
            if item.moment_id == moment_id:
                return item
        return None

    def create(
        self,
        *,
        video_id: str,
        start_sec: float,
        note: str,
        end_sec: float | None = None,
    ) -> SavedMoment:
        cleaned = note.strip()
        if not cleaned:
            raise ValueError("Moment note cannot be empty.")
        clean_start = round(max(0.0, float(start_sec)), 3)
        clean_end = None
        if end_sec is not None:
            clean_end = round(max(clean_start, float(end_sec)), 3)
        moment = SavedMoment(
            moment_id=f"mom_{uuid.uuid4().hex[:12]}",
            video_id=video_id,
            start_sec=clean_start,
            end_sec=clean_end,
            note=cleaned,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with _moment_file_lock(self.moments_path):
            items = self._read_unlocked()
            items.append(moment)
            self._write_unlocked(items)
        return moment

    def update(
        self,
        moment_id: str,
        *,
        note: str,
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> SavedMoment | None:
        cleaned = note.strip()
        if not cleaned:
            raise ValueError("Moment note cannot be empty.")
        with _moment_file_lock(self.moments_path):
            items = self._read_unlocked()
            updated_item: SavedMoment | None = None
            for i, existing in enumerate(items):
                if existing.moment_id == moment_id:
                    new_start = round(max(0.0, float(start_sec)), 3) if start_sec is not None else existing.start_sec
                    new_end = existing.end_sec
                    if end_sec is not None:
                        new_end = round(max(new_start, float(end_sec)), 3)
                    elif new_end is not None and new_end < new_start:
                        new_end = new_start
                    updated_item = existing.model_copy(
                        update={"note": cleaned, "start_sec": new_start, "end_sec": new_end}
                    )
                    items[i] = updated_item
                    break
            if updated_item is None:
                return None
            self._write_unlocked(items)
            return updated_item

    def delete(self, moment_id: str) -> bool:
        with _moment_file_lock(self.moments_path):
            items = self._read_unlocked()
            remaining = [m for m in items if m.moment_id != moment_id]
            if len(remaining) == len(items):
                return False
            self._write_unlocked(remaining)
            return True
