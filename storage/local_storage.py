from datetime import datetime, timezone
from pathlib import Path
import shutil
import uuid

from config import settings
from storage.base import StorageBackend


class LocalStorageBackend(StorageBackend):
    def ensure_container(self, event_id: int, share_slug: str, event_date: str) -> str:
        container = settings.storage_local_root / share_slug
        container.mkdir(parents=True, exist_ok=True)
        return str(container)

    def save_original(self, container_ref: str, filename: str, data: bytes) -> str:
        container = Path(container_ref)
        dest = container / filename
        if dest.exists():
            dest = container / f"{uuid.uuid4().hex[:8]}_{filename}"
        dest.write_bytes(data)
        return dest.relative_to(settings.storage_local_root).as_posix()

    def get_original(self, storage_ref: str) -> bytes:
        return (settings.storage_local_root / storage_ref).read_bytes()

    def delete_container(self, container_ref: str) -> None:
        shutil.rmtree(container_ref, ignore_errors=True)

    def delete_file(self, storage_ref: str) -> bool:
        path = settings.storage_local_root / storage_ref
        try:
            if path.exists() and path.is_file():
                path.unlink()
                return True
        except Exception:
            pass
        return False

    def container_exists(self, container_ref: str) -> bool:
        if not container_ref:
            return True
        return Path(container_ref).is_dir()

    def list_files(self, container_ref: str) -> list[str]:
        container = Path(container_ref)
        if not container.exists():
            return []
        return [
            entry.relative_to(settings.storage_local_root).as_posix()
            for entry in container.iterdir()
            if entry.is_file()
        ]

    def list_containers(self) -> list[dict]:
        root = settings.storage_local_root
        if not root.exists():
            return []
        result = []
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            created_at = datetime.fromtimestamp(
                entry.stat().st_ctime, tz=timezone.utc
            ).isoformat()
            result.append({"name": entry.name, "created_at": created_at})
        return result
