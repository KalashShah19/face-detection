"""Application configuration loaded from config.yaml."""
from pathlib import Path
import sys
import yaml


def _app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


_root = _app_root()
_internal = _root / "_internal"
if _internal.exists() and str(_internal) not in sys.path:
    sys.path.insert(0, str(_internal))


class Settings:
    def __init__(self, data: dict, root: Path):
        self.root = root

        self.server_host = data["server"]["host"]
        self.server_port = int(data["server"]["port"])

        self.storage_backend = data["storage"]["backend"]
        self.storage_local_root = self._resolve(data["storage"]["local"]["root"])
        gd = data["storage"].get("google_drive") or {}
        self.google_client_secret = self._resolve(gd.get("client_secret", "config/google_oauth_client_secret.json"))
        self.google_token = self._resolve(gd.get("token", "config/token.json"))

        paths = data["paths"]
        self.db_path = self._resolve(paths["db_path"])
        self.vector_store_dir = self._resolve(paths["vector_store_dir"])
        self.model_cache_dir = self._resolve(paths["model_cache_dir"])
        self.thumbnail_dir = self._resolve(paths["thumbnail_dir"])
        self.session_secret_file = self._resolve(paths["session_secret_file"])

        fm = data["face_matching"]
        self.default_threshold = float(fm["default_threshold"])
        self.detection_size = int(fm["detection_size"])

        jobs = data["jobs"]
        self.reconcile_interval_minutes = float(jobs["reconcile_interval_minutes"])
        self.worker_concurrency = int(jobs.get("worker_concurrency", 2))
        self.face_model_pool_size = int(jobs.get("model_pool_size", 2))
        self.batch_size = int(jobs.get("batch_size", 8))

        log = data["logging"]
        self.log_level = str(log["level"]).upper()
        self.log_dir = self._resolve(log["log_dir"])

        self.static_dir = root / "static"

    def _resolve(self, relative) -> Path:
        return (self.root / relative).resolve()

    def ensure_dirs(self):
        for p in (
            self.db_path.parent,
            self.vector_store_dir,
            self.model_cache_dir,
            self.thumbnail_dir,
            self.storage_local_root,
            self.log_dir,
            self.session_secret_file.parent,
        ):
            p.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    root = _app_root()
    config_path = root / "config.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    s = Settings(data, root)
    s.ensure_dirs()
    return s


settings = load_settings()
