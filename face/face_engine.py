"""Face detection and embedding engine with multiple model hosting support.

Provides a thread-safe FaceModelPool that maintains multiple instances of
FaceAnalysis (AuraFace), allowing background worker threads to run face
detection and embedding extraction concurrently.
"""
import contextlib
import logging
import queue
import threading
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

from config import settings

logger = logging.getLogger(__name__)

DEFAULT_POOL_SIZE = int(getattr(settings, "face_model_pool_size", 2))


def _create_single_face_app():
    from huggingface_hub import snapshot_download
    from insightface.app import FaceAnalysis

    model_dir = settings.model_cache_dir / "auraface"
    if not model_dir.exists() or not any(model_dir.iterdir()):
        snapshot_download(repo_id="fal/AuraFace-v1", local_dir=str(model_dir))

    app = FaceAnalysis(
        name=str(model_dir),
        root=str(settings.model_cache_dir),
        allowed_modules=["detection", "recognition"],
        providers=["CPUExecutionProvider"],
    )
    app.prepare(ctx_id=-1, det_size=(settings.detection_size, settings.detection_size))
    logger.info("Loaded face model instance: %s", app.models)
    return app


class FaceModelPool:
    """Pool of multiple FaceAnalysis instances to allow concurrent inference."""

    def __init__(self, size: int = DEFAULT_POOL_SIZE):
        self._size = max(1, size)
        self._pool = queue.Queue(maxsize=self._size)
        self._lock = threading.Lock()
        self._created = 0

    def _ensure_capacity(self):
        with self._lock:
            while self._created < self._size:
                logger.info(
                    "Initializing face model instance %d of %d (parallel model hosting)...",
                    self._created + 1,
                    self._size,
                )
                app = _create_single_face_app()
                self._pool.put(app)
                self._created += 1

    @contextlib.contextmanager
    def acquire(self):
        if self._created < self._size:
            self._ensure_capacity()
        app = self._pool.get()
        try:
            yield app
        finally:
            self._pool.put(app)


_MODEL_POOL = FaceModelPool(size=DEFAULT_POOL_SIZE)


def get_face_app():
    """Backward compatibility helper: returns a model instance from the pool."""
    if _MODEL_POOL._created == 0:
        _MODEL_POOL._ensure_capacity()
    app = _MODEL_POOL._pool.get()
    _MODEL_POOL._pool.put(app)
    return app


class DetectedFace:
    def __init__(
        self,
        bbox: tuple[int, int, int, int],
        det_score: float,
        embedding: np.ndarray,
    ):
        self.bbox = bbox
        self.det_score = det_score
        self.embedding = embedding


def decode_image_bgr(raw_bytes: bytes) -> np.ndarray:
    img = Image.open(BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGB")
    rgb = np.array(img)
    return rgb[:, :, ::-1]


def detect_faces(bgr_image: np.ndarray) -> list[DetectedFace]:
    """Detect faces and extract embeddings using an acquired model instance from the pool."""
    with _MODEL_POOL.acquire() as app:
        faces = app.get(bgr_image)

    detected = []
    for face in faces:
        x1, y1, x2, y2 = face.bbox
        bbox = (int(x1), int(y1), int(x2 - x1), int(y2 - y1))
        detected.append(
            DetectedFace(
                bbox=bbox,
                det_score=float(face.det_score),
                embedding=face.normed_embedding,
            )
        )
    return detected
