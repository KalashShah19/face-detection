from config import settings
from storage.local_storage import LocalStorageBackend


def get_storage():
    if settings.storage_backend == "local":
        return LocalStorageBackend()
    raise NotImplementedError(f"storage backend {settings.storage_backend!r} not implemented yet")
