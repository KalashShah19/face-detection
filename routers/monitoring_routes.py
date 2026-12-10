"""Owner-only monitoring: jobs list and per-event vector-store stats."""
from fastapi import APIRouter, Depends, HTTPException

from auth import owner_auth
from db import database
from face import vector_store

router = APIRouter(prefix="/api", tags=["monitoring"])


@router.get("/jobs")
async def get_jobs(
    event_id: int | None = None,
    status: str | None = None,
    owner: dict = Depends(owner_auth.require_owner),
):
    return database.list_jobs(event_id=event_id, status=status)


@router.get("/reports")
async def get_reports(owner: dict = Depends(owner_auth.require_owner)):
    return database.get_reports_summary(owner["id"])


@router.get("/searchers")
async def get_searchers(owner: dict = Depends(owner_auth.require_owner)):
    return database.list_all_searchers(owner["id"])


@router.delete("/searchers/{searcher_id}")
async def delete_searcher_endpoint(
    searcher_id: int,
    owner: dict = Depends(owner_auth.require_owner),
):
    success = database.delete_searcher(searcher_id, owner["id"])
    if not success:
        raise HTTPException(404, "searcher not found")
    return {"deleted": True, "searcher_id": searcher_id}


@router.post("/searchers/delete-duplicates")
async def delete_duplicate_searchers_endpoint(
    event_id: int | None = None,
    owner: dict = Depends(owner_auth.require_owner),
):
    deleted_count = database.delete_duplicate_searchers(owner["id"], event_id)
    return {"deleted_count": deleted_count}


@router.get("/downloads")
async def get_downloads(owner: dict = Depends(owner_auth.require_owner)):
    return database.list_all_downloads(owner["id"])


@router.get("/event-status")
@router.get("/vector-stores")
async def get_event_status(owner: dict = Depends(owner_auth.require_owner)):
    rows = []
    for event in database.list_events(owner["id"]):
        stats = vector_store.get_stats(event["id"])
        has_active_job = bool(
            database.list_jobs(event_id=event["id"], status="running")
            or database.list_jobs(event_id=event["id"], status="queued")
        )
        if has_active_job:
            status_value = "in_progress"
        elif stats.get("count", 0) > 0:
            status_value = "completed"
        else:
            status_value = "empty"
        rows.append({**event, **stats, "status": status_value})

    rows.sort(key=lambda r: r["status"] != "in_progress")
    return rows
