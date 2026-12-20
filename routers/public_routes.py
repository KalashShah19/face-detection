"""Searcher-facing routes: scoped entirely by share_slug or a searcher token, no owner auth.

Authorization model for image access (thumbnail/original): once a searcher token is
issued for an event, it grants access to that WHOLE event's images, not a per-image
allowlist tied to that searcher's own match results. This matches the plan's stated
design ("a matched searcher gets full gallery access to their own results") and keeps
things simple: verifying a per-image allowlist would mean cross-checking every
thumbnail/original request against that searcher's search_results, which the plan does
not ask for. The one place a stricter per-owner check IS enforced is re-fetching a
search run's results (/search-runs/{run_id}/results), where a token from a different
searcher in the same event is explicitly rejected with 403.
"""

import asyncio
from pathlib import Path
import re
import tempfile
import zipfile

from starlette.background import BackgroundTask
from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from auth import searcher_auth
from config import settings
from db import database
from face import face_engine, similarity
from storage import get_storage

router = APIRouter(tags=["public"])


@router.get("/events/{share_slug}")
def serve_search_page(share_slug: str):
    return FileResponse(str(settings.static_dir / "search.html"))


@router.get("/api/public/events/{share_slug}")
def get_public_event(share_slug: str):
    event = database.get_event_by_slug(share_slug)
    if event is None:
        raise HTTPException(404, "event not found")
    return {"name": event["name"], "event_date": event["event_date"]}


def _run_search_sync(share_slug: str, name: str, phone: str, data: bytes) -> dict:
    event = database.get_event_by_slug(share_slug)
    if event is None:
        raise HTTPException(404, "event not found")

    bgr = face_engine.decode_image_bgr(data)
    faces = face_engine.detect_faces(bgr)
    if not faces:
        raise HTTPException(422, "no_face_detected")

    # -- Enhancement #11: process selfie in memory only, don't persist --
    # We no longer save the searcher's selfie to event storage.
    # The face embedding is extracted in-memory and used for matching.
    # No selfie_storage_ref is stored.

    def _area(f):
        _, _, w, h = f.bbox
        return w * h

    chosen = max(faces, key=lambda f: (_area(f), f.det_score))

    # Create searcher record WITHOUT a selfie_storage_ref (pass None)
    searcher_id = database.create_searcher(
        event["id"], name, phone, None
    )

    matches = similarity.search(
        event["id"], chosen.embedding, settings.default_threshold
    )

    faces_meta = database.get_faces_by_ids([face_id for face_id, _ in matches])
    face_to_image = {f["id"]: f["image_id"] for f in faces_meta}

    # Deduplicate: keep best score per image
    best_by_image = {}
    for face_id, score in matches:
        image_id = face_to_image.get(face_id)
        if image_id is None:
            continue
        current = best_by_image.get(image_id)
        if current is None or score > current[0]:
            best_by_image[image_id] = (score, face_id)

    run_id = database.create_search_run(
        searcher_id, event["id"], settings.default_threshold
    )
    for image_id, (score, face_id) in best_by_image.items():
        database.create_search_result(run_id, image_id, score, face_id)

    token = searcher_auth.issue_token(searcher_id, event["id"])

    results = sorted(
        (
            {
                "image_id": image_id,
                "thumbnail_url": f"/api/public/images/{image_id}/thumbnail",
                "similarity_score": score,
            }
            for image_id, (score, _face_id) in best_by_image.items()
        ),
        key=lambda r: r["similarity_score"],
        reverse=True,
    )

    return {"run_id": run_id, "searcher_token": token, "results": results}


@router.post("/api/public/events/{share_slug}/search")
async def submit_search(
    share_slug: str,
    name: str = Form(...),
    phone: str = Form(...),
    selfie: UploadFile = File(...),
):
    data = await selfie.read()
    return await asyncio.to_thread(_run_search_sync, share_slug, name, phone, data)


@router.get("/api/public/search-runs/{run_id}/results")
def get_search_run_results(
    run_id: int, x_searcher_token: str = Header(...)
):
    run = database.get_search_run(run_id)
    if run is None:
        raise HTTPException(404, "search run not found")

    searcher_id = searcher_auth.verify_token(x_searcher_token, run["event_id"])
    if searcher_id != run["searcher_id"]:
        raise HTTPException(403, "not authorized for this search run")

    results = database.list_search_results(run_id)
    return sorted(
        (
            {
                "image_id": r["image_id"],
                "thumbnail_url": f"/api/public/images/{r['image_id']}/thumbnail",
                "similarity_score": r["similarity_score"],
            }
            for r in results
        ),
        key=lambda r: r["similarity_score"],
        reverse=True,
    )


@router.get("/api/public/images/{image_id}/thumbnail")
def get_thumbnail(image_id: int, x_searcher_token: str = Header(...)):
    image = database.get_image(image_id)
    if image is None:
        raise HTTPException(404, "image not found")

    # Verify the searcher token grants access to this event
    searcher_auth.verify_token(x_searcher_token, image["event_id"])

    thumb_path = (
        settings.thumbnail_dir / str(image["event_id"]) / f"{image_id}.jpg"
    )
    if not thumb_path.exists():
        raise HTTPException(404, "thumbnail not available yet")

    return FileResponse(str(thumb_path))


@router.get("/api/public/images/{image_id}/original")
def get_original(
    image_id: int,
    x_searcher_token: str | None = Header(None),
    token: str | None = Query(None),
    download: int = 0,
):
    actual_token = x_searcher_token or token
    if not actual_token:
        raise HTTPException(401, "searcher token required")

    image = database.get_image(image_id)
    if image is None:
        raise HTTPException(404, "image not found")

    searcher_id = searcher_auth.verify_token(actual_token, image["event_id"])

    data = get_storage().get_original(image["storage_ref"])

    if download:
        database.record_download(image["event_id"], image_id, searcher_id)
    else:
        database.record_preview(image["event_id"], image_id, searcher_id)

    ext = Path(image["storage_ref"]).suffix.lower()
    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
    }
    media_type = media_types.get(ext, "image/jpeg")
    filename_ext = ext if ext in media_types else ".jpg"

    disposition = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": f'{disposition}; filename="photo-{image_id}{filename_ext}"',
        "X-Content-Type-Options": "nosniff",
    }
    if download:
        headers["Cache-Control"] = "no-store"

    return Response(
        content=data,
        media_type=media_type,
        headers=headers,
    )


# -- Enhancement #8: public endpoint to list ALL event images for gallery view --
@router.get("/api/public/events/{share_slug}/images")
def list_event_images(
    share_slug: str, x_searcher_token: str = Header(...)
):
    """Return all image IDs and thumbnail URLs for a given event, allowing
    searchers to browse the full event gallery."""
    event = database.get_event_by_slug(share_slug)
    if event is None:
        raise HTTPException(404, "event not found")

    searcher_auth.verify_token(x_searcher_token, event["id"])

    images = database.list_images(event["id"])
    return [
        {
            "image_id": img["id"],
            "thumbnail_url": f"/api/public/images/{img['id']}/thumbnail",
        }
        for img in images
        if img["status"] in ("processed", "no_faces")
    ]


class DownloadZipRequest(BaseModel):
    image_ids: list[int] | None = None
    run_id: int | None = None


def _create_zip_response(
    share_slug: str,
    token: str | None,
    run_id: int | None = None,
    image_ids: list[int] | None = None,
) -> FileResponse:
    if not token:
        raise HTTPException(401, "searcher token required")

    event = database.get_event_by_slug(share_slug)
    if event is None:
        raise HTTPException(404, "event not found")

    searcher_id = searcher_auth.verify_token(token, event["id"])

    target_image_ids: list[int] = []

    if image_ids:
        target_image_ids = [int(i) for i in image_ids]
    elif run_id is not None:
        run = database.get_search_run(run_id)
        if run is None or run["event_id"] != event["id"]:
            raise HTTPException(404, "search run not found")
        if run["searcher_id"] != searcher_id:
            raise HTTPException(403, "not authorized for this search run")
        results = database.list_search_results(run_id)
        target_image_ids = [r["image_id"] for r in results]
    else:
        # Fall back to latest search run for this searcher
        latest_run = database.get_latest_search_run_for_searcher(searcher_id, event["id"])
        if latest_run is not None:
            results = database.list_search_results(latest_run["id"])
            target_image_ids = [r["image_id"] for r in results]

    if not target_image_ids:
        raise HTTPException(400, "no images specified or found to download")

    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp_path = Path(tmp_file.name)
    tmp_file.close()

    storage = get_storage()
    used_names: set[str] = set()
    downloaded_ids: list[int] = []
    count = 0

    try:
        # Use ZIP_STORED (no re-compression) because JPEG/PNG photos are already
        # compressed. ZIP_DEFLATED wastes 100% CPU for 20-60s+ on large DSLR
        # galleries (causing iOS Safari / proxy timeouts) for ~0.1% size savings.
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_STORED) as zf:
            for img_id in target_image_ids:
                img = database.get_image(img_id)
                if not img or img["event_id"] != event["id"]:
                    continue

                orig_filename = Path(img["storage_ref"]).name
                ext = Path(orig_filename).suffix or ".jpg"
                arcname = orig_filename
                if not arcname or arcname in used_names:
                    arcname = f"photo_{img['id']}{ext}"
                if arcname in used_names:
                    arcname = f"photo_{img['id']}_{count + 1}{ext}"

                local_path = (
                    settings.storage_local_root / img["storage_ref"]
                    if settings.storage_backend == "local"
                    else None
                )
                try:
                    if local_path is not None and local_path.is_file():
                        zf.write(local_path, arcname=arcname)
                    else:
                        data = storage.get_original(img["storage_ref"])
                        zf.writestr(arcname, data)
                except Exception:
                    continue

                used_names.add(arcname)
                count += 1
                downloaded_ids.append(img["id"])

        if count == 0:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(404, "no photos available to download")

        for img_id in downloaded_ids:
            try:
                database.record_download(event["id"], img_id, searcher_id)
            except Exception:
                pass

        safe_name = re.sub(r"[^\w\-_]", "_", event["name"]).strip("_") or event["share_slug"]
        zip_filename = f"{safe_name}_photos.zip"

        # Pass filename= once (FileResponse sets Content-Disposition: attachment
        # automatically). Avoid setting a second Content-Disposition header in
        # headers={}, which causes strict iOS Safari / WebKit download errors.
        return FileResponse(
            path=str(tmp_path),
            media_type="application/zip",
            filename=zip_filename,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
            background=BackgroundTask(tmp_path.unlink, missing_ok=True),
        )
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


@router.get("/api/public/events/{share_slug}/download-zip")
def download_zip_get(
    share_slug: str,
    token: str | None = Query(None),
    run_id: int | None = Query(None),
    image_ids: str | None = Query(None),
    x_searcher_token: str | None = Header(None),
):
    actual_token = x_searcher_token or token
    ids_list = None
    if image_ids:
        try:
            ids_list = [int(i.strip()) for i in image_ids.split(",") if i.strip()]
        except ValueError:
            raise HTTPException(400, "invalid image_ids parameter")
    return _create_zip_response(share_slug, actual_token, run_id, ids_list)


@router.post("/api/public/events/{share_slug}/download-zip")
def download_zip_post(
    share_slug: str,
    payload: DownloadZipRequest | None = None,
    token: str | None = Query(None),
    x_searcher_token: str | None = Header(None),
):
    actual_token = x_searcher_token or token
    image_ids = payload.image_ids if payload else None
    run_id = payload.run_id if payload else None
    return _create_zip_response(share_slug, actual_token, run_id, image_ids)
