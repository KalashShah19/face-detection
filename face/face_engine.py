"""Face detection and embedding engine with multiple model hosting support.

Provides a thread-safe FaceModelPool that maintains multiple instances of
FaceAnalysis (AuraFace), allowing background worker threads to run face
detection and embedding extraction concurrently.
"""
import contextlib
import logging
import os
import queue
import threading
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

from config import settings

logger = logging.getLogger(__name__)

DEFAULT_POOL_SIZE = int(getattr(settings, "face_model_pool_size", 2))
_download_lock = threading.Lock()


def _create_single_face_app():
    import onnxruntime
    from huggingface_hub import snapshot_download
    from insightface.app import FaceAnalysis
    from insightface.model_zoo import model_zoo

    model_dir = settings.model_cache_dir / "auraface"
    with _download_lock:
        if not model_dir.exists() or not any(model_dir.iterdir()):
            snapshot_download(repo_id="fal/AuraFace-v1", local_dir=str(model_dir))

    det_onnx = model_dir / "scrfd_10g_bnkps.onnx"
    rec_onnx = model_dir / "glintr100.onnx"
    providers = ["CPUExecutionProvider"]

    # Cap per-session ONNX threads so concurrent background workers do not
    # oversubscribe CPU cores and starve the HTTP server.
    cpu_count = os.cpu_count() or 4
    intra_threads = max(1, min(4, cpu_count // max(1, DEFAULT_POOL_SIZE)))
    sess_options = onnxruntime.SessionOptions()
    sess_options.intra_op_num_threads = intra_threads
    sess_options.inter_op_num_threads = 1

    if det_onnx.exists() and rec_onnx.exists():
        # Load only the two required AuraFace models directly, skipping unused
        # landmark/genderage ONNX files (~143 MB) that FaceAnalysis would
        # otherwise parse and discard on every instance load.
        onnxruntime.set_default_logger_severity(3)
        det_model = model_zoo.get_model(
            str(det_onnx), providers=providers, sess_options=sess_options
        )
        rec_model = model_zoo.get_model(
            str(rec_onnx), providers=providers, sess_options=sess_options
        )
        app = FaceAnalysis.__new__(FaceAnalysis)
        app.liveness_mode = "normal"
        app.liveness_threshold = 0.5
        app.addons = {}
        app.model_package = None
        app.model_dir = str(model_dir.resolve())
        app.det_model = det_model
        app.models = {"detection": det_model, "recognition": rec_model}
    else:
        app = FaceAnalysis(
            name=str(model_dir),
            root=str(settings.model_cache_dir),
            allowed_modules=["detection", "recognition"],
            providers=providers,
            sess_options=sess_options,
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
        self._preloader_running = False
        self._last_error: Exception | None = None

    def _preload_loop(self):
        try:
            while True:
                with self._lock:
                    if self._created >= self._size:
                        self._preloader_running = False
                        return
                    slot_num = self._created + 1

                logger.info(
                    "Initializing face model instance %d of %d in background...",
                    slot_num,
                    self._size,
                )
                app = _create_single_face_app()
                with self._lock:
                    self._created += 1
                    self._last_error = None
                self._pool.put(app)
        except Exception as exc:
            logger.exception("Failed while preloading face model instance")
            with self._lock:
                self._last_error = exc
                self._preloader_running = False

    def preload_async(self) -> bool:
        """Start staggered background loading of remaining model instances.

        Loads one instance at a time in a background daemon thread so the first
        instance becomes available as fast as possible without CPU/disk
        thrashing, while remaining pool slots warm up right behind it.

        Returns True if a background loader thread was started, False otherwise.
        """
        with self._lock:
            if self._created >= self._size or self._preloader_running:
                return False
            self._preloader_running = True
            self._last_error = None

        t = threading.Thread(
            target=self._preload_loop,
            name="face-model-preloader",
            daemon=True,
        )
        t.start()
        logger.info(
            "Started background preloader for up to %d face model instance(s)",
            self._size,
        )
        return True

    @contextlib.contextmanager
    def acquire(self):
        self.preload_async()
        while True:
            try:
                app = self._pool.get(timeout=0.5)
                break
            except queue.Empty:
                with self._lock:
                    if self._created == 0 and not self._preloader_running:
                        err = self._last_error or RuntimeError(
                            "No face model instances available"
                        )
                        raise err
        try:
            yield app
        finally:
            self._pool.put(app)


_MODEL_POOL = FaceModelPool(size=DEFAULT_POOL_SIZE)


def preload_models_async() -> bool:
    """Trigger non-blocking background loading of face model instances."""
    return _MODEL_POOL.preload_async()


def get_face_app():
    """Backward compatibility helper: returns a model instance from the pool."""
    with _MODEL_POOL.acquire() as app:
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
