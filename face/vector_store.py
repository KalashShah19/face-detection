"""Thread-safe vector store for face embeddings (.npz files per event)."""
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from config import settings

_cache: dict[int, tuple[np.ndarray, np.ndarray]] = {}
_LOCK = threading.Lock()


def _path(event_id: int) -> Path:
    return settings.vector_store_dir / f"{event_id}.npz"


def load_vectors(event_id: int) -> tuple[np.ndarray, np.ndarray]:
    with _LOCK:
        if event_id in _cache:
            return _cache[event_id]
        path = _path(event_id)
        if not path.exists():
            result = (
                np.zeros((0,), dtype=np.int64),
                np.zeros((0, 512), dtype=np.float32),
            )
        else:
            with np.load(path) as data:
                result = (data["face_ids"], data["embeddings"])
        _cache[event_id] = result
        return result


def save_vectors(event_id: int, face_ids: np.ndarray, embeddings: np.ndarray) -> None:
    with _LOCK:
        path = _path(event_id)
        tmp_path = path.with_name(path.name + ".tmp")

        with open(tmp_path, "wb") as f:
            np.savez(f, face_ids=face_ids, embeddings=embeddings)
        os.replace(tmp_path, path)
        _cache[event_id] = (face_ids, embeddings)


def upsert_vectors(event_id: int, new_face_ids: list[int], new_embeddings: list) -> None:
    with _LOCK:
        if event_id in _cache:
            face_ids, embeddings = _cache[event_id]
        else:
            path = _path(event_id)
            if not path.exists():
                face_ids = np.zeros((0,), dtype=np.int64)
                embeddings = np.zeros((0, 512), dtype=np.float32)
            else:
                with np.load(path) as data:
                    face_ids = data["face_ids"]
                    embeddings = data["embeddings"]

        keep_mask = ~np.isin(face_ids, new_face_ids)
        combined_ids = np.concatenate(
            [face_ids[keep_mask], np.array(new_face_ids, dtype=np.int64)]
        )
        combined_embeddings = np.concatenate(
            [embeddings[keep_mask], np.array(new_embeddings, dtype=np.float32)]
        )

        path = _path(event_id)
        tmp_path = path.with_name(path.name + ".tmp")
        with open(tmp_path, "wb") as f:
            np.savez(f, face_ids=combined_ids, embeddings=combined_embeddings)
        os.replace(tmp_path, path)
        _cache[event_id] = (combined_ids, combined_embeddings)


def remove_vectors(event_id: int, face_ids_to_remove: list[int]) -> None:
    with _LOCK:
        if event_id in _cache:
            face_ids, embeddings = _cache[event_id]
        else:
            path = _path(event_id)
            if not path.exists():
                return
            with np.load(path) as data:
                face_ids = data["face_ids"]
                embeddings = data["embeddings"]

        keep_mask = ~np.isin(face_ids, face_ids_to_remove)
        new_ids = face_ids[keep_mask]
        new_embs = embeddings[keep_mask]

        path = _path(event_id)
        tmp_path = path.with_name(path.name + ".tmp")
        with open(tmp_path, "wb") as f:
            np.savez(f, face_ids=new_ids, embeddings=new_embs)
        os.replace(tmp_path, path)
        _cache[event_id] = (new_ids, new_embs)


def delete_event_vectors(event_id: int) -> None:
    with _LOCK:
        _path(event_id).unlink(missing_ok=True)
        _cache.pop(event_id, None)


def get_stats(event_id: int) -> dict:
    face_ids, embeddings = load_vectors(event_id)
    path = _path(event_id)
    if not path.exists():
        return {"count": 0, "dim": 0, "file_size_bytes": 0, "last_updated": None}
    stat = path.stat()
    return {
        "count": len(face_ids),
        "dim": embeddings.shape[1] if len(embeddings.shape) > 1 else 0,
        "file_size_bytes": stat.st_size,
        "last_updated": datetime.fromtimestamp(
            stat.st_mtime, tz=timezone.utc
        ).isoformat(),
    }
