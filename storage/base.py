from abc import ABC, abstractmethod


class StorageBackend(ABC):
    @abstractmethod
    def ensure_container(self, event_id: int, share_slug: str, event_date: str) -> str:
        pass

    @abstractmethod
    def save_original(self, container_ref: str, filename: str, data: bytes) -> str:
        pass

    @abstractmethod
    def get_original(self, storage_ref: str) -> bytes:
        pass

    @abstractmethod
    def delete_container(self, container_ref: str) -> None:
        pass

    @abstractmethod
    def delete_file(self, storage_ref: str) -> bool:
        pass

    @abstractmethod
    def list_files(self, container_ref: str) -> list[str]:
        pass

    @abstractmethod
    def container_exists(self, container_ref: str) -> bool:
        pass

    @abstractmethod
    def list_containers(self) -> list[dict]:
        pass
