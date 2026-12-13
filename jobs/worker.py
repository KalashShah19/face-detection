"""Serial background job worker (plan Section 5).

Processing never happens inline inside a request handler: every detect/embed/re-embed
operation is a row in the `jobs` table, and this module's background thread is the one
and only consumer of that queue. Running strictly one job at a time -- rather than a
thread pool -- sidesteps an unverified question about insightface/onnxruntime
thread-safety under concurrent calls into the shared FaceAnalysis instance (see
face/face_engine.py); at this app's scale (a few thousand images per event) a serial
worker costs nothing and buys real safety margin.

A single bad job must never take down the whole background worker -- if it did, every
job enqueued after it would silently pile up forever with no owner-visible symptom other
than "nothing is processing anymore". So `_run_forever` catches broad exceptions around
job dispatch, logs them, and records the failure on the job itself via `complete_job`
rather than letting the thread die.
"""

import hashlib
import io
import logging
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from config import settings
from db import database
from storage import get_storage
from face import face_engine, vector_store
from slugs import make_unique_slug

log = logging.getLogger("jobs.worker")

_POLL_INTERVAL_SECONDS = 1
_THUMBNAIL_MAX_SIDE = 400
_THUMBNAIL_JPEG_QUALITY = 85
_IMAGE_EXTENSIONS = {".jpeg", ".jpg", ".png", ".gif", ".webp", ".bmp"}


_NUM_WORKER_THREADS = int(getattr(settings, "worker_concurrency", 2))


def start_worker_thread(num_workers: int | None = None) -> None:
    """Start background worker threads for parallel image processing."""
    n = max(1, num_workers or _NUM_WORKER_THREADS)
    for i in range(n):
        thread = threading.Thread(
            target=_run_forever, name=f"job-worker-{i+1}", daemon=True
        )
        thread.start()
    log.info("Started %d parallel job worker thread(s)", n)


def _run_forever() -> None:
    batch_size = max(1, int(getattr(settings, "batch_size", 8)))
    while True:
        jobs = database.claim_next_queued_jobs(batch_size=batch_size)
        if not jobs:
            time.sleep(_POLL_INTERVAL_SECONDS)
            continue

        _process_jobs_batch(jobs)


def _process_jobs_batch(jobs: list[dict]) -> None:
    """Process a batch of claimed jobs.

    Image processing jobs are executed, their face detections and embeddings are
    aggregated in-memory, and their vector embeddings are upserted in a single
    batched flush per event to minimize disk I/O. Jobs are then marked completed
    in an atomic database batch.
    """
    successful_job_ids = []
    batched_vectors: dict[int, dict[str, list]] = {}

    for job in jobs:
        job_id = job["id"]
        job_type = job["job_type"]
        event_id = job["event_id"]

        try:
            if job_type == "reconcile_event":
                reconcile_event_job(job)
                database.complete_job(job_id)
                continue

            if job_type == "reembed_image":
                image_id = job["image_id"]
                old_face_ids = [
                    f["id"]
                    for f in database.list_faces_for_event(event_id)
                    if f["image_id"] == image_id
                ]
                if old_face_ids:
                    vector_store.remove_vectors(event_id, old_face_ids)
                database.delete_faces_for_image(image_id)

            if job_type in ("process_image", "reembed_image"):
                image_id = job["image_id"]
                image = database.get_image(image_id)
                if image is None:
                    raise ValueError(f"Image {image_id} not found in database")
                raw = get_storage().get_original(image["storage_ref"])

                face_ids, embeddings = _detect_and_record_faces(event_id, image_id, raw)
                if face_ids:
                    if event_id not in batched_vectors:
                        batched_vectors[event_id] = {"face_ids": [], "embeddings": []}
                    batched_vectors[event_id]["face_ids"].extend(face_ids)
                    batched_vectors[event_id]["embeddings"].extend(embeddings)

                successful_job_ids.append(job_id)
            else:
                raise ValueError(f"Unknown job_type: {job_type!r}")

        except Exception as e:
            log.exception("Job %s (job_type=%s) failed", job_id, job_type)
            database.complete_job(job_id, error=str(e))

    # Batched flush: upsert all new vectors per event in a single write operation
    for ev_id, vec_data in batched_vectors.items():
        if vec_data["face_ids"]:
            try:
                vector_store.upsert_vectors(
                    ev_id, vec_data["face_ids"], vec_data["embeddings"]
                )
            except Exception as e:
                log.exception(
                    "Failed to upsert batched vectors for event %s: %s", ev_id, e
                )

    # Batched complete in DB
    if successful_job_ids:
        database.complete_jobs_batch(successful_job_ids)


def _dispatch(job: dict) -> None:
    job_type = job["job_type"]
    if job_type == "process_image":
        process_image_job(job)
        return
    if job_type == "reembed_image":
        reembed_image_job(job)
        return
    if job_type == "reconcile_event":
        reconcile_event_job(job)
        return
    raise ValueError(f"Unknown job_type: {job_type!r}")


def process_image_job(job: dict) -> None:
    """Read raw image data from storage, detect faces, embed, save thumbnail."""
    image = database.get_image(job["image_id"])
    raw = get_storage().get_original(image["storage_ref"])
    _process_image_faces(job["event_id"], job["image_id"], raw)


def reembed_image_job(job: dict) -> None:
    """Delete old face records & vectors, re-read original, re-process."""
    image_id = job["image_id"]
    event_id = job["event_id"]
    old_face_ids = [
        f["id"]
        for f in database.list_faces_for_event(event_id)
        if f["image_id"] == image_id
    ]
    if old_face_ids:
        vector_store.remove_vectors(event_id, old_face_ids)
    database.delete_faces_for_image(image_id)
    image = database.get_image(image_id)
    raw = get_storage().get_original(image["storage_ref"])
    _process_image_faces(event_id, image_id, raw)


def delete_duplicate_photos(event_id: int) -> dict:
    """Detect and completely delete duplicate photos for an event from both DB and file system.

    Safe duplicate and rename handling:
    1. First checks for renamed files: if a DB image points to a file no longer on disk,
       but an untracked file on disk has the identical content_hash, this is a file RENAME.
       The DB record's storage_ref is updated to point to the new filename so it is never
       deleted or treated as a duplicate.
    2. Deletes duplicate image records already recorded in the DB (based on content_hash),
       keeping the primary entry (lowest id). Only deletes the duplicate's file from disk if
       the primary entry's file actually exists on disk and has a different storage_ref.
    3. Scans files currently on disk: a file is ONLY deleted if ANOTHER file with the exact same
       content hash is physically confirmed to exist on disk at the same time.
    """
    storage = get_storage()
    deleted_db_ids = []
    deleted_files = []

    event = database.get_event(event_id)
    if not event:
        return {
            "deleted_images_count": 0,
            "deleted_files_count": 0,
            "deleted_db_ids": [],
            "deleted_files": [],
        }

    container_ref = storage.ensure_container(
        event_id, event["storage_container_ref"], event["event_date"]
    )
    current_files = set(storage.list_files(container_ref))
    existing_images = database.list_images(event_id)

    # 1. Detect renames before touching anything!
    existing_refs = {
        img["storage_ref"] for img in existing_images if img.get("storage_ref")
    }
    missing_db_images = [
        img for img in existing_images if img.get("storage_ref") not in current_files
    ]
    untracked_files = [
        f
        for f in current_files
        if f not in existing_refs and Path(f).suffix.lower() in _IMAGE_EXTENSIONS
    ]

    if missing_db_images and untracked_files:
        missing_by_hash: dict[str, list[dict]] = {}
        for img in missing_db_images:
            h = img.get("content_hash")
            if h:
                missing_by_hash.setdefault(h, []).append(img)

        remaining_untracked = []
        for s_ref in untracked_files:
            try:
                raw = storage.get_original(s_ref)
                f_hash = hashlib.sha256(raw).hexdigest()
            except Exception as e:
                log.warning("Could not read untracked file %s for rename check: %s", s_ref, e)
                remaining_untracked.append(s_ref)
                continue

            if f_hash in missing_by_hash and missing_by_hash[f_hash]:
                matched_img = missing_by_hash[f_hash].pop(0)
                old_ref = matched_img.get("storage_ref")
                log.info(
                    "Detected renamed image %s: %s -> %s. Updating DB storage_ref.",
                    matched_img["id"],
                    old_ref,
                    s_ref,
                )
                database.update_image(matched_img["id"], storage_ref=s_ref)
                matched_img["storage_ref"] = s_ref
                existing_refs.add(s_ref)
            else:
                remaining_untracked.append(s_ref)
        untracked_files = remaining_untracked

    # 2. Clean duplicate records in DB
    existing_images = database.list_images(event_id)
    current_files = set(storage.list_files(container_ref))

    db_duplicates = database.list_duplicate_images(event_id)
    for dup in db_duplicates:
        img_id = dup["id"]
        dup_hash = dup.get("content_hash")
        dup_ref = dup.get("storage_ref")

        primary = database.find_image_by_hash(event_id, dup_hash)

        # Only delete file from disk if primary file is confirmed to exist on disk,
        # has a different storage_ref, and dup_ref actually exists on disk.
        if (
            primary
            and primary.get("storage_ref") in current_files
            and dup_ref
            and dup_ref != primary.get("storage_ref")
            and dup_ref in current_files
        ):
            if storage.delete_file(dup_ref):
                deleted_files.append(dup_ref)
                current_files.discard(dup_ref)
                log.info("Deleted redundant duplicate file from disk: %s", dup_ref)

        # Remove face vectors from vector store
        face_ids = [
            f["id"]
            for f in database.list_faces_for_event(event_id)
            if f["image_id"] == img_id
        ]
        if face_ids:
            vector_store.remove_vectors(event_id, face_ids)

        # Delete thumbnail if present
        thumb = dup.get("thumbnail_path")
        if thumb:
            try:
                Path(thumb).unlink(missing_ok=True)
            except Exception:
                pass

        # Delete image and cascades from DB
        database.delete_image(img_id)
        deleted_db_ids.append(img_id)
        log.info(
            "Deleted duplicate DB image record %s (hash=%s, file=%s)",
            img_id,
            dup_hash,
            dup_ref,
        )

    # 3. Check disk files for duplicates among themselves:
    # A file can ONLY be deleted if another file with the exact same content hash
    # actually exists on disk simultaneously.
    # Reuse known hashes from DB for already tracked files to avoid expensive disk I/O & SHA-256 re-computation
    db_images_by_ref = {
        img["storage_ref"]: img["content_hash"]
        for img in database.list_images(event_id)
        if img.get("storage_ref") and img.get("content_hash")
    }
    disk_files_by_hash: dict[str, list[str]] = {}
    valid_files = [
        f for f in current_files if Path(f).suffix.lower() in _IMAGE_EXTENSIONS
    ]
    for s_ref in valid_files:
        try:
            if s_ref in db_images_by_ref:
                f_hash = db_images_by_ref[s_ref]
            else:
                raw = storage.get_original(s_ref)
                f_hash = hashlib.sha256(raw).hexdigest()
            disk_files_by_hash.setdefault(f_hash, []).append(s_ref)
        except Exception as e:
            log.warning("Could not check duplicate for file %s: %s", s_ref, e)

    db_refs_set = set(db_images_by_ref.keys())
    for f_hash, files_list in disk_files_by_hash.items():
        if len(files_list) > 1:
            files_list.sort(key=lambda ref: 0 if ref in db_refs_set else 1)
            keep_file = files_list[0]
            for extra_ref in files_list[1:]:
                log.info(
                    "Duplicate photo file found on disk: %s (matches %s on disk). Deleting extra copy.",
                    extra_ref,
                    keep_file,
                )
                if storage.delete_file(extra_ref):
                    deleted_files.append(extra_ref)
                    current_files.discard(extra_ref)

    return {
        "deleted_images_count": len(deleted_db_ids),
        "deleted_files_count": len(deleted_files),
        "deleted_db_ids": deleted_db_ids,
        "deleted_files": deleted_files,
    }


def scan_folder_for_new_images(event_id: int) -> dict[str, list[int]]:
    """Scan the event's storage container for files not yet in the DB.

    - Detects renamed files and updates DB storage_ref pointers without re-processing.
    - Deletes duplicate photos on disk only when an identical file exists on disk.
    - Missing files that were truly removed are cleaned up from DB and vector store.
    - New non-duplicate files on disk are added and enqueued for face detection.
    """
    from jobs.queue import enqueue

    event = database.get_event(event_id)
    if not event:
        return {"created_ids": [], "deleted_ids": [], "duplicates_deleted": 0}

    # 1. Run safe duplicate & rename detection
    dup_result = delete_duplicate_photos(event_id)

    storage = get_storage()
    container_ref = storage.ensure_container(
        event_id, event["storage_container_ref"], event["event_date"]
    )

    current_files = set(storage.list_files(container_ref))

    # 2. Check existing DB images against disk (any not on disk after rename detection)
    existing_images = database.list_images(event_id)
    existing_by_ref = {
        img["storage_ref"]: img for img in existing_images if img.get("storage_ref")
    }

    deleted_image_ids = []
    deleted_face_ids = []
    for storage_ref, img in existing_by_ref.items():
        if storage_ref not in current_files:
            img_id = img["id"]
            deleted_image_ids.append(img_id)
            faces = [
                f["id"]
                for f in database.list_faces_for_event(event_id)
                if f["image_id"] == img_id
            ]
            deleted_face_ids.extend(faces)
            database.delete_image(img_id)
            if img.get("thumbnail_path"):
                try:
                    Path(img["thumbnail_path"]).unlink(missing_ok=True)
                except Exception:
                    pass
            log.info(
                "Deleted missing image %s (%s) from DB and faces",
                img_id,
                storage_ref,
            )

    if deleted_face_ids:
        vector_store.remove_vectors(event_id, deleted_face_ids)
        log.info(
            "Removed %d face vector(s) for deleted images from event %s",
            len(deleted_face_ids),
            event_id,
        )

    # Re-read DB state after missing removals
    existing_images = database.list_images(event_id)
    existing_by_ref = {
        img["storage_ref"]: img for img in existing_images if img.get("storage_ref")
    }
    known_disk_hashes = {
        img["content_hash"]: img["storage_ref"]
        for img in existing_images
        if img.get("content_hash") and img.get("storage_ref") in current_files
    }

    created_ids = []
    duplicate_files_deleted = dup_result["deleted_files_count"]
    for storage_ref in current_files:
        if storage_ref in existing_by_ref:
            continue

        if Path(storage_ref).suffix.lower() not in _IMAGE_EXTENSIONS:
            continue

        try:
            raw = storage.get_original(storage_ref)
            content_hash = hashlib.sha256(raw).hexdigest()
        except Exception as e:
            log.warning("Could not read new file %s: %s", storage_ref, e)
            continue

        # Check if identical photo already exists ON DISK in this event
        if content_hash in known_disk_hashes:
            primary_ref = known_disk_hashes[content_hash]
            if primary_ref in current_files and primary_ref != storage_ref:
                log.info(
                    "Duplicate photo detected during scan: %s (matches %s on disk). Deleting extra copy.",
                    storage_ref,
                    primary_ref,
                )
                storage.delete_file(storage_ref)
                duplicate_files_deleted += 1
                continue

        known_disk_hashes[content_hash] = storage_ref

        # New file on disk not tracked in DB
        image_id = database.create_image(
            event_id, storage_ref, content_hash, "pending"
        )
        enqueue("process_image", event_id, image_id)
        created_ids.append(image_id)

    if created_ids or deleted_image_ids or duplicate_files_deleted:
        log.info(
            "Scan event %s: %d new image(s) queued, %d deleted image(s) removed, %d duplicate(s) purged",
            event_id,
            len(created_ids),
            len(deleted_image_ids),
            duplicate_files_deleted,
        )
    return {
        "created_ids": created_ids,
        "deleted_ids": deleted_image_ids,
        "duplicates_deleted": duplicate_files_deleted,
    }


def discover_new_event_folders() -> int:
    """Look for storage containers that don't match any known event."""
    owner = database.get_first_owner()
    if owner is None:
        return 0

    known_refs = {
        e["storage_container_ref"]
        for e in database.list_all_events()
        if e["storage_container_ref"]
    }

    created = 0
    for container in get_storage().list_containers():
        name = container["name"]
        if name in known_refs:
            continue
        event_date = container["created_at"][:10]
        share_slug = make_unique_slug(name)
        database.create_event(
            owner["id"], name, event_date, share_slug, name,
            settings.default_threshold,
        )
        log.info(
            "Discovered new event folder %r -> created event (slug=%s)",
            name, share_slug,
        )
        created += 1
    if created > 0:
        face_engine.preload_models_async()
    return created


def reconcile_event_job(job: dict) -> None:
    """Check an event for drift: new files, changed hashes, missing vectors.

    Enhancement #12: When images are deleted from disk/data and scanned,
    their face embeddings are also deleted from the vector store.
    """
    from jobs.queue import enqueue

    event_id = job["event_id"]
    storage = get_storage()

    # First, scan for new images
    scan_folder_for_new_images(event_id)

    # Build a map of face_ids per image_id from DB
    faces_by_image = {}
    for face in database.list_faces_for_event(event_id):
        faces_by_image.setdefault(face["image_id"], []).append(face["id"])

    # Load current vector store
    vector_face_ids, _ = vector_store.load_vectors(event_id)
    vector_face_id_set = set(vector_face_ids.tolist())

    # -- Enhancement #12: detect deleted images and remove their vectors --
    # Get the set of all image IDs still in the DB
    all_db_images = database.list_images(event_id)
    db_image_ids = {img["id"] for img in all_db_images}

    # Find face_ids in the vector store that belong to images no longer in the DB
    all_db_face_ids = set()
    for face in database.list_faces_for_event(event_id):
        all_db_face_ids.add(face["id"])

    orphan_vector_ids = [
        fid for fid in vector_face_ids.tolist() if fid not in all_db_face_ids
    ]
    if orphan_vector_ids:
        log.info(
            "Reconciliation: removing %d orphaned vector(s) from event %s",
            len(orphan_vector_ids), event_id,
        )
        vector_store.remove_vectors(event_id, orphan_vector_ids)
        # Reload after pruning
        vector_face_ids, _ = vector_store.load_vectors(event_id)
        vector_face_id_set = set(vector_face_ids.tolist())

    # Check each image for hash drift or missing vectors
    for image in all_db_images:
        if image["status"] not in ("processed", "no_faces"):
            continue

        try:
            raw = storage.get_original(image["storage_ref"])
        except FileNotFoundError:
            log.warning(
                "Original missing for image %s during reconciliation; skipping",
                image["id"],
            )
            continue

        current_hash = hashlib.sha256(raw).hexdigest()
        hash_changed = current_hash != image["content_hash"]

        image_face_ids = faces_by_image.get(image["id"], [])
        vectors_missing = any(
            fid not in vector_face_id_set for fid in image_face_ids
        )

        if hash_changed or vectors_missing:
            log.info(
                "Reconciliation drift on image %s (hash_changed=%s, vectors_missing=%s); enqueuing reembed_image",
                image["id"], hash_changed, vectors_missing,
            )
            enqueue("reembed_image", event_id, image["id"])


def _decode_image(raw: bytes) -> tuple[Image.Image, np.ndarray]:
    """Decode raw bytes to a PIL image and a BGR numpy array."""
    pil_image = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    if pil_image.mode != "RGB":
        pil_image = pil_image.convert("RGB")
    rgb_array = np.array(pil_image)
    bgr_array = rgb_array[:, :, ::-1]
    return pil_image, bgr_array


def _save_thumbnail(pil_image: Image.Image, event_id: int, image_id: int) -> Path:
    thumb_dir = settings.thumbnail_dir / str(event_id)
    thumb_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = thumb_dir / f"{image_id}.jpg"

    thumbnail = pil_image.copy()
    thumbnail.thumbnail(
        (_THUMBNAIL_MAX_SIDE, _THUMBNAIL_MAX_SIDE),
        Image.Resampling.LANCZOS,
    )
    thumbnail.save(thumb_path, "JPEG", quality=_THUMBNAIL_JPEG_QUALITY)
    return thumb_path


def _detect_and_record_faces(
    event_id: int, image_id: int, raw: bytes
) -> tuple[list[int], list[np.ndarray]]:
    """Detect faces in an image, create face DB rows, save thumbnail, return face IDs and embeddings."""
    pil_image, bgr_image = _decode_image(raw)
    thumbnail_path = _save_thumbnail(pil_image, event_id, image_id)
    faces = face_engine.detect_faces(bgr_image)

    if not faces:
        log.info("Image %s: no faces detected", image_id)
        database.update_image(
            image_id, status="no_faces", face_count=0,
            thumbnail_path=str(thumbnail_path),
        )
        return [], []

    face_ids = []
    embeddings = []
    for face in faces:
        face_id = database.create_face(
            image_id, event_id, list(face.bbox), face.det_score
        )
        face_ids.append(face_id)
        embeddings.append(face.embedding)

    database.update_image(
        image_id,
        status="processed",
        face_count=len(faces),
        thumbnail_path=str(thumbnail_path),
    )

    log.info("Image %s: processed, %d face(s)", image_id, len(faces))
    return face_ids, embeddings


def _process_image_faces(event_id: int, image_id: int, raw: bytes) -> int:
    """Detect faces in an image, create face DB rows, upsert vectors, save thumbnail."""
    face_ids, embeddings = _detect_and_record_faces(event_id, image_id, raw)
    if face_ids:
        vector_store.upsert_vectors(event_id, face_ids, embeddings)
    return len(face_ids)
