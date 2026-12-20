"""Event management routes for authenticated owners."""
import asyncio
import hashlib
from pathlib import Path
import shutil

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from auth import owner_auth
from config import settings
from db import database
from face import face_engine, vector_store
from jobs import queue as job_queue
from jobs.worker import (
    delete_duplicate_photos,
    discover_new_event_folders,
    scan_folder_for_new_images,
)
from slugs import make_unique_slug
from storage import get_storage

router = APIRouter(prefix="/api/events", tags=["events"])


def _get_owned_event(event_id: int, owner_id: int) -> dict:
    event = database.get_event(event_id)
    if event is None or event["owner_id"] != owner_id:
        raise HTTPException(404, "event not found")
    return event


def _create_event_sync(owner_id: int, name: str, event_date: str) -> dict:
    share_slug = make_unique_slug(name)
    event_id = database.create_event(
        owner_id, name, event_date, share_slug, share_slug
    )
    get_storage().ensure_container(event_id, share_slug, event_date)
    face_engine.preload_models_async()
    return database.get_event(event_id)


@router.post("")
@router.post("/")
async def create_event(
    request: Request,
    owner: dict = Depends(owner_auth.require_owner),
):
    body = await request.json()
    return await asyncio.to_thread(
        _create_event_sync, owner["id"], body["name"], body["event_date"]
    )


@router.get("")
@router.get("/")
def list_events_route(owner: dict = Depends(owner_auth.require_owner)):
    discover_new_event_folders()
    events = database.list_events(owner["id"])
    storage = get_storage()
    for event in events:
        ref = event["storage_container_ref"]
        full_ref = str(settings.storage_local_root / ref) if ref else ref
        event["folder_missing"] = not storage.container_exists(full_ref)
    return events


@router.get("/storage-root")
def get_storage_root(owner: dict = Depends(owner_auth.require_owner)):
    return {"path": str(settings.storage_local_root)}


@router.post("/scan-folders")
def scan_folders(owner: dict = Depends(owner_auth.require_owner)):
    created = discover_new_event_folders()
    for ev in database.list_events(owner["id"]):
        scan_folder_for_new_images(ev["id"])
    return {"created": created}


@router.get("/{event_id}")
def get_event_route(
    event_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    event = dict(_get_owned_event(event_id, owner["id"]))
    scan_folder_for_new_images(event_id)
    event["folder_path"] = str(
        settings.storage_local_root / event["storage_container_ref"]
    )
    return event


def _update_event_sync(event_id: int, owner_id: int, name, event_date) -> dict:
    _get_owned_event(event_id, owner_id)
    database.update_event(event_id, name=name, event_date=event_date)
    return database.get_event(event_id)


@router.put("/{event_id}")
async def update_event_route(
    event_id: int,
    request: Request,
    owner: dict = Depends(owner_auth.require_owner),
):
    body = await request.json()
    return await asyncio.to_thread(
        _update_event_sync,
        event_id,
        owner["id"],
        body.get("name"),
        body.get("event_date"),
    )


@router.delete("/{event_id}")
def delete_event_route(
    event_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    event = _get_owned_event(event_id, owner["id"])
    if event["storage_container_ref"]:
        get_storage().delete_container(
            str(settings.storage_local_root / event["storage_container_ref"])
        )
    vector_store.delete_event_vectors(event_id)
    shutil.rmtree(
        settings.thumbnail_dir / str(event_id),
        ignore_errors=True,
    )
    database.delete_event_cascade(event_id)
    return {"deleted": True}


def _save_uploaded_files_sync(
    event_id: int, owner_id: int, payloads: list[tuple[str, bytes]]
) -> dict:
    event = _get_owned_event(event_id, owner_id)
    container_ref = get_storage().ensure_container(
        event_id, event["storage_container_ref"], event["event_date"]
    )
    created = []
    duplicates = []
    seen_hashes = set()
    for filename, data in payloads:
        content_hash = hashlib.sha256(data).hexdigest()
        if content_hash in seen_hashes:
            duplicates.append(None)
            continue
        existing = database.find_image_by_hash(event_id, content_hash)
        if existing is not None:
            duplicates.append(existing["id"])
            seen_hashes.add(content_hash)
            continue
        seen_hashes.add(content_hash)
        storage_ref = get_storage().save_original(container_ref, filename, data)
        image_id = database.create_image(
            event_id, storage_ref, content_hash, "pending"
        )
        job_queue.enqueue("process_image", event_id, image_id)
        created.append(image_id)
    return {"created": created, "duplicates": duplicates}


@router.post("/{event_id}/images")
async def upload_images(
    event_id: int,
    files: list[UploadFile] = File(...),
    owner: dict = Depends(owner_auth.require_owner),
):
    payloads = [(file.filename, await file.read()) for file in files]
    return await asyncio.to_thread(
        _save_uploaded_files_sync, event_id, owner["id"], payloads
    )


def _replace_image_sync(
    event_id: int, image_id: int, owner_id: int, filename: str, data: bytes
) -> dict:
    event = _get_owned_event(event_id, owner_id)
    image = database.get_image(image_id)
    if image is None or image["event_id"] != event_id:
        raise HTTPException(404, "image not found")
    content_hash = hashlib.sha256(data).hexdigest()
    container_ref = get_storage().ensure_container(
        event_id, event["storage_container_ref"], event["event_date"]
    )
    storage_ref = get_storage().save_original(container_ref, filename, data)
    database.update_image(
        image_id,
        storage_ref=storage_ref,
        content_hash=content_hash,
        status="pending",
    )
    job_queue.enqueue("reembed_image", event_id, image_id)
    return {"queued": True}


@router.put("/{event_id}/images/{image_id}")
async def replace_image(
    event_id: int,
    image_id: int,
    file: UploadFile = File(...),
    owner: dict = Depends(owner_auth.require_owner),
):
    data = await file.read()
    return await asyncio.to_thread(
        _replace_image_sync, event_id, image_id, owner["id"], file.filename, data
    )


@router.get("/{event_id}/images")
def list_images_route(
    event_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    _get_owned_event(event_id, owner["id"])
    scan_folder_for_new_images(event_id)
    return database.list_images(event_id)


@router.get("/{event_id}/images/{image_id}/status")
def image_status(
    event_id: int,
    image_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    _get_owned_event(event_id, owner["id"])
    image = database.get_image(image_id)
    if image is None or image["event_id"] != event_id:
        raise HTTPException(404, "image not found")
    return {"status": image["status"], "face_count": image["face_count"]}


@router.get("/{event_id}/images/{image_id}/thumbnail")
def get_owner_thumbnail(
    event_id: int,
    image_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    _get_owned_event(event_id, owner["id"])
    image = database.get_image(image_id)
    if image is None or image["event_id"] != event_id:
        raise HTTPException(404, "image not found")
    if not image["thumbnail_path"] or not Path(image["thumbnail_path"]).exists():
        raise HTTPException(404, "thumbnail not available yet")
    return FileResponse(image["thumbnail_path"])


@router.post("/{event_id}/scan-folder")
def scan_folder(
    event_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    _get_owned_event(event_id, owner["id"])
    result = scan_folder_for_new_images(event_id)
    created_ids = result.get("created_ids", []) if isinstance(result, dict) else result
    deleted_ids = result.get("deleted_ids", []) if isinstance(result, dict) else []
    duplicates_deleted = result.get("duplicates_deleted", 0) if isinstance(result, dict) else 0
    return {
        "found": len(created_ids),
        "image_ids": created_ids,
        "deleted": len(deleted_ids),
        "deleted_ids": deleted_ids,
        "duplicates_deleted": duplicates_deleted,
    }


@router.post("/{event_id}/delete-duplicates")
def delete_duplicate_photos_endpoint(
    event_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    _get_owned_event(event_id, owner["id"])
    result = delete_duplicate_photos(event_id)
    return result


@router.delete("/{event_id}/images/{image_id}")
def delete_image_endpoint(
    event_id: int,
    image_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    event = _get_owned_event(event_id, owner["id"])
    image = database.get_image(image_id)
    if image is None or image["event_id"] != event_id:
        raise HTTPException(404, "image not found")

    # 1. Remove original file from storage / disk
    if image.get("storage_ref"):
        try:
            (settings.storage_local_root / image["storage_ref"]).unlink(missing_ok=True)
        except Exception:
            pass

    # 2. Remove thumbnail
    if image.get("thumbnail_path"):
        try:
            Path(image["thumbnail_path"]).unlink(missing_ok=True)
        except Exception:
            pass

    # 3. Remove face vectors from vector store
    faces = [
        f["id"]
        for f in database.list_faces_for_event(event_id)
        if f["image_id"] == image_id
    ]
    if faces:
        vector_store.remove_vectors(event_id, faces)

    # 4. Delete DB rows
    database.delete_image(image_id)

    return {"deleted": True, "image_id": image_id}


@router.delete("/{event_id}/images")
def delete_all_images_endpoint(
    event_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    event = _get_owned_event(event_id, owner["id"])
    images = database.list_images(event_id)
    deleted_ids = []
    for image in images:
        if image.get("storage_ref"):
            try:
                (settings.storage_local_root / image["storage_ref"]).unlink(missing_ok=True)
            except Exception:
                pass
        if image.get("thumbnail_path"):
            try:
                Path(image["thumbnail_path"]).unlink(missing_ok=True)
            except Exception:
                pass
        database.delete_image(image["id"])
        deleted_ids.append(image["id"])

    vector_store.delete_event_vectors(event_id)
    return {"deleted_count": len(deleted_ids)}
