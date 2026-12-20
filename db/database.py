"""Plain sqlite3 data-access layer -- no ORM, no connection pooling.

Every function opens its own connection via get_connection(), does its work,
commits, and closes. That's wasteful at large scale but irrelevant here (a
single local app, small-medium data) and it keeps every function trivially
independent of any shared state. Rows are always converted to plain dicts
before being returned so callers elsewhere never need to know this module
uses sqlite3.Row under the hood.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from config import settings

SCHEMA_PATH = settings.root / "db" / "schema.sql"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_connection()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.commit()
    finally:
        conn.close()


def create_owner(email: str, password_hash: str, password_salt: str, display_name: str) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO owners (email, password_hash, password_salt, display_name, created_at) VALUES (?, ?, ?, ?, ?)",
            (email, password_hash, password_salt, display_name, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_owner_by_email(email: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM owners WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_owner_by_id(owner_id: int) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM owners WHERE id = ?", (owner_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_first_owner() -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM owners ORDER BY id ASC LIMIT 1").fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_event(
    owner_id: int,
    name: str,
    event_date: str,
    share_slug: str,
    storage_container_ref: str,
) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO events (owner_id, name, event_date, share_slug, storage_container_ref, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (owner_id, name, event_date, share_slug, storage_container_ref, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_event(event_id: int) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_event_by_slug(share_slug: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM events WHERE share_slug = ?", (share_slug,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_events(owner_id: int) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                e.*,
                (SELECT COUNT(*) FROM event_images ei WHERE ei.event_id = e.id) AS image_count,
                (SELECT COUNT(*) FROM downloads d WHERE d.event_id = e.id) AS downloads_count,
                (SELECT COUNT(DISTINCT d2.searcher_id) FROM downloads d2 WHERE d2.event_id = e.id)
                    AS unique_downloaders_count
            FROM events e
            WHERE e.owner_id = ?
            ORDER BY e.created_at DESC
            """,
            (owner_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def update_event(event_id: int, name: str | None = None, event_date: str | None = None):
    set_clauses = []
    values = []
    if name is not None:
        set_clauses.append("name = ?")
        values.append(name)
    if event_date is not None:
        set_clauses.append("event_date = ?")
        values.append(event_date)
    if not set_clauses:
        return
    values.append(event_id)
    conn = get_connection()
    try:
        conn.execute(f"UPDATE events SET {', '.join(set_clauses)} WHERE id = ?", values)
        conn.commit()
    finally:
        conn.close()


def delete_event_cascade(event_id: int):
    conn = get_connection()
    try:
        try:
            conn.execute(
                "DELETE FROM search_results WHERE search_run_id IN (SELECT id FROM search_runs WHERE event_id = ?)",
                (event_id,),
            )
            conn.execute("DELETE FROM search_runs WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM downloads WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM previews WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM faces WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM jobs WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM event_images WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM searchers WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def list_all_events() -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM events ORDER BY id ASC").fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def create_image(event_id: int, storage_ref: str, content_hash: str, status: str) -> int:
    conn = get_connection()
    try:
        now = _now()
        cur = conn.execute(
            "INSERT INTO event_images (event_id, storage_ref, content_hash, thumbnail_path, face_count, status, uploaded_at, updated_at) VALUES (?, ?, ?, NULL, 0, ?, ?, ?)",
            (event_id, storage_ref, content_hash, status, now, now),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_image(image_id: int) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM event_images WHERE id = ?", (image_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_images(event_id: int) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM event_images WHERE event_id = ? ORDER BY id ASC",
            (event_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def find_image_by_hash(event_id: int, content_hash: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM event_images WHERE event_id = ? AND content_hash = ?",
            (event_id, content_hash),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_duplicate_images(event_id: int) -> list[dict]:
    """Find all duplicate images in an event by content_hash.

    Keeps the earliest/primary entry (lowest id) for each content_hash,
    and returns all subsequent duplicate records so they can be completely deleted.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, event_id, storage_ref, content_hash, thumbnail_path, status, uploaded_at
            FROM event_images
            WHERE event_id = ?
              AND content_hash IS NOT NULL
              AND content_hash != ''
            ORDER BY content_hash, id ASC
            """,
            (event_id,),
        ).fetchall()

        seen_hashes = set()
        duplicates = []
        for row in rows:
            h = row["content_hash"]
            if h in seen_hashes:
                duplicates.append(dict(row))
            else:
                seen_hashes.add(h)
        return duplicates
    finally:
        conn.close()


def update_image(image_id: int, **fields):
    allowed = {"storage_ref", "thumbnail_path", "face_count", "content_hash", "status"}
    set_clauses = []
    values = []
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"update_image: unsupported field {key!r}")
        set_clauses.append(f"{key} = ?")
        values.append(value)
    set_clauses.append("updated_at = ?")
    values.append(_now())
    values.append(image_id)

    conn = get_connection()
    try:
        conn.execute(
            f"UPDATE event_images SET {', '.join(set_clauses)} WHERE id = ?",
            values,
        )
        conn.commit()
    finally:
        conn.close()


def delete_image(image_id: int) -> None:
    """Delete an image and its associated results, downloads, jobs, and faces (Enhancement #12)."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM search_results WHERE image_id = ?", (image_id,))
        conn.execute("DELETE FROM downloads WHERE image_id = ?", (image_id,))
        conn.execute("DELETE FROM previews WHERE image_id = ?", (image_id,))
        conn.execute("DELETE FROM jobs WHERE image_id = ?", (image_id,))
        conn.execute("DELETE FROM faces WHERE image_id = ?", (image_id,))
        conn.execute("DELETE FROM event_images WHERE id = ?", (image_id,))
        conn.commit()
    finally:
        conn.close()


def list_images_by_status(event_id: int, status: str) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM event_images WHERE event_id = ? AND status = ? ORDER BY id ASC",
            (event_id, status),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_faces_for_image(image_id: int):
    conn = get_connection()
    try:
        conn.execute("DELETE FROM faces WHERE image_id = ?", (image_id,))
        conn.commit()
    finally:
        conn.close()


def create_face(image_id: int, event_id: int, bbox: list, det_score: float) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO faces (image_id, event_id, bbox, det_score, created_at) VALUES (?, ?, ?, ?, ?)",
            (image_id, event_id, json.dumps(bbox), det_score, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_faces_for_event(event_id: int) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM faces WHERE event_id = ? ORDER BY id ASC",
            (event_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_faces_by_ids(face_ids: list[int]) -> list[dict]:
    if not face_ids:
        return []
    conn = get_connection()
    try:
        placeholders = ",".join("?" for _ in face_ids)
        rows = conn.execute(
            f"SELECT * FROM faces WHERE id IN ({placeholders})",
            list(face_ids),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def create_searcher(
    event_id: int,
    name: str,
    phone: str,
    selfie_image_path: str | None,
) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO searchers (event_id, name, phone, selfie_image_path, submitted_at) VALUES (?, ?, ?, ?, ?)",
            (event_id, name, phone, selfie_image_path, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def delete_searcher(searcher_id: int, owner_id: int) -> bool:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT s.id, s.selfie_image_path
            FROM searchers s
            JOIN events e ON e.id = s.event_id
            WHERE s.id = ? AND e.owner_id = ?
            """,
            (searcher_id, owner_id),
        ).fetchone()
        if not row:
            return False

        selfie_path = row["selfie_image_path"]

        conn.execute(
            "DELETE FROM search_results WHERE search_run_id IN (SELECT id FROM search_runs WHERE searcher_id = ?)",
            (searcher_id,),
        )
        conn.execute("DELETE FROM search_runs WHERE searcher_id = ?", (searcher_id,))
        conn.execute("DELETE FROM downloads WHERE searcher_id = ?", (searcher_id,))
        conn.execute("DELETE FROM previews WHERE searcher_id = ?", (searcher_id,))
        conn.execute("DELETE FROM searchers WHERE id = ?", (searcher_id,))
        conn.commit()

        if selfie_path:
            try:
                Path(selfie_path).unlink(missing_ok=True)
            except Exception:
                pass

        return True
    finally:
        conn.close()


def create_search_run(searcher_id: int, event_id: int, threshold_used: float) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO search_runs (searcher_id, event_id, threshold_used, created_at) VALUES (?, ?, ?, ?)",
            (searcher_id, event_id, threshold_used, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def create_search_result(
    search_run_id: int,
    image_id: int,
    similarity_score: float,
    matched_face_id: int | None,
):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO search_results (search_run_id, image_id, similarity_score, matched_face_id) VALUES (?, ?, ?, ?)",
            (search_run_id, image_id, similarity_score, matched_face_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_search_run(run_id: int) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM search_runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_search_results(run_id: int) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT image_id, similarity_score, matched_face_id FROM search_results WHERE search_run_id = ? ORDER BY similarity_score DESC",
            (run_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_latest_search_run_for_searcher(searcher_id: int, event_id: int) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM search_runs WHERE searcher_id = ? AND event_id = ? ORDER BY id DESC LIMIT 1",
            (searcher_id, event_id),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_job(job_type: str, event_id: int, image_id: int | None = None) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO jobs (job_type, event_id, image_id, status, created_at) VALUES (?, ?, ?, 'queued', ?)",
            (job_type, event_id, image_id, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def claim_next_queued_job() -> dict | None:
    jobs = claim_next_queued_jobs(batch_size=1)
    return jobs[0] if jobs else None


def claim_next_queued_jobs(batch_size: int = 8) -> list[dict]:
    """Atomically claim a batch of queued jobs for batch processing."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status = 'queued' ORDER BY id ASC LIMIT ?",
            (batch_size,),
        ).fetchall()
        if not rows:
            conn.commit()
            return []
        jobs = [dict(row) for row in rows]
        now = _now()
        job_ids = [j["id"] for j in jobs]
        placeholders = ",".join("?" for _ in job_ids)
        conn.execute(
            f"UPDATE jobs SET status = 'running', started_at = ? WHERE id IN ({placeholders})",
            [now] + job_ids,
        )
        conn.commit()
        for j in jobs:
            j["status"] = "running"
            j["started_at"] = now
        return jobs
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def complete_job(job_id: int, error: str | None = None):
    status = "failed" if error else "completed"
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE jobs SET status = ?, finished_at = ?, error_message = ? WHERE id = ?",
            (status, _now(), error, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def complete_jobs_batch(job_ids: list[int]):
    """Mark a batch of successfully processed jobs as completed."""
    if not job_ids:
        return
    conn = get_connection()
    try:
        now = _now()
        placeholders = ",".join("?" for _ in job_ids)
        conn.execute(
            f"UPDATE jobs SET status = 'completed', finished_at = ? WHERE id IN ({placeholders})",
            [now] + job_ids,
        )
        conn.commit()
    finally:
        conn.close()


def list_jobs(
    event_id: int | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    conditions = []
    values = []
    if event_id is not None:
        conditions.append("event_id = ?")
        values.append(event_id)
    if status is not None:
        conditions.append("status = ?")
        values.append(status)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    values.append(limit)

    conn = get_connection()
    try:
        rows = conn.execute(
            f"SELECT * FROM jobs {where_clause} ORDER BY created_at DESC LIMIT ?",
            values,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def record_download(event_id: int, image_id: int, searcher_id: int):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO downloads (event_id, image_id, searcher_id, downloaded_at) VALUES (?, ?, ?, ?)",
            (event_id, image_id, searcher_id, _now()),
        )
        conn.commit()
    finally:
        conn.close()


def record_preview(event_id: int, image_id: int, searcher_id: int):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO previews (event_id, image_id, searcher_id, previewed_at) VALUES (?, ?, ?, ?)",
            (event_id, image_id, searcher_id, _now()),
        )
        conn.commit()
    finally:
        conn.close()


def get_reports_summary(owner_id: int) -> dict:
    conn = get_connection()
    try:
        totals = dict(
            conn.execute(
                """
            SELECT
                (SELECT COUNT(*) FROM events WHERE owner_id = :oid) AS total_events,
                (SELECT COUNT(*) FROM event_images ei JOIN events e ON e.id = ei.event_id
                    WHERE e.owner_id = :oid) AS total_images,
                (SELECT COUNT(*) FROM search_runs sr JOIN events e ON e.id = sr.event_id
                    WHERE e.owner_id = :oid) AS total_searches,
                (SELECT COUNT(*) FROM downloads d JOIN events e ON e.id = d.event_id
                    WHERE e.owner_id = :oid) AS total_downloads,
                (SELECT COUNT(DISTINCT s.phone) FROM searchers s JOIN events e ON e.id = s.event_id
                    WHERE e.owner_id = :oid) AS unique_searchers
            """,
                {"oid": owner_id},
            ).fetchone()
        )

        per_event_rows = conn.execute(
            """
            SELECT
                e.id, e.name, e.event_date,
                (SELECT COUNT(*) FROM search_runs sr WHERE sr.event_id = e.id) AS searches,
                (SELECT COUNT(DISTINCT sr2.id) FROM search_runs sr2
                    JOIN search_results sres ON sres.search_run_id = sr2.id
                    WHERE sr2.event_id = e.id) AS matched_searches,
                (SELECT COUNT(*) FROM downloads d WHERE d.event_id = e.id) AS downloads,
                (SELECT COUNT(DISTINCT d2.searcher_id) FROM downloads d2
                    WHERE d2.event_id = e.id) AS unique_downloaders,
                (SELECT COUNT(*) FROM search_results sres2
                    JOIN search_runs sr3 ON sr3.id = sres2.search_run_id
                    WHERE sr3.event_id = e.id) AS results_shown
            FROM events e
            WHERE e.owner_id = :oid
            ORDER BY e.created_at DESC
            """,
            {"oid": owner_id},
        ).fetchall()

        per_event = []
        for row in per_event_rows:
            row = dict(row)
            searches = row["searches"]
            results_shown = row["results_shown"]
            row["zero_result_searches"] = searches - row["matched_searches"]
            row["success_rate"] = (row["matched_searches"] / searches) if searches else 0.0
            row["download_rate"] = (row["downloads"] / results_shown) if results_shown else 0.0
            per_event.append(row)

        top_images_rows = conn.execute(
            """
            SELECT sres.image_id, e.id AS event_id, e.name AS event_name, COUNT(*) AS match_count
            FROM search_results sres
            JOIN search_runs sr ON sr.id = sres.search_run_id
            JOIN events e ON e.id = sr.event_id
            WHERE e.owner_id = :oid
            GROUP BY sres.image_id
            ORDER BY match_count DESC
            LIMIT 10
            """,
            {"oid": owner_id},
        ).fetchall()

        return {
            "totals": totals,
            "per_event": per_event,
            "top_images": [dict(r) for r in top_images_rows],
        }
    finally:
        conn.close()


def list_all_searchers(owner_id: int) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                s.id, s.name, s.phone, s.submitted_at,
                e.id AS event_id, e.name AS event_name,
                (SELECT COUNT(*) FROM search_runs sr
                    JOIN search_results sres ON sres.search_run_id = sr.id
                    WHERE sr.searcher_id = s.id) AS matches_found,
                (SELECT COUNT(*) FROM downloads d WHERE d.searcher_id = s.id) AS downloads_count,
                (SELECT COUNT(*) FROM previews p WHERE p.searcher_id = s.id) AS previews_count,
                (SELECT COUNT(DISTINCT p2.image_id) FROM previews p2 WHERE p2.searcher_id = s.id) AS unique_previews_count
            FROM searchers s
            JOIN events e ON e.id = s.event_id
            WHERE e.owner_id = ?
            ORDER BY s.submitted_at DESC
            """,
            (owner_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_duplicate_searchers(owner_id: int, event_id: int | None = None) -> int:
    """Find and delete duplicate searcher entries (same trimmed/lower name & phone).
    Keeps the newest entry (highest id) and cleans up all older duplicates."""
    conn = get_connection()
    try:
        query = """
            SELECT s.id, s.event_id, LOWER(TRIM(s.name)) as clean_name, TRIM(s.phone) as clean_phone
            FROM searchers s
            JOIN events e ON e.id = s.event_id
            WHERE e.owner_id = ?
        """
        params = [owner_id]
        if event_id:
            query += " AND s.event_id = ?"
            params.append(event_id)
        query += " ORDER BY s.id DESC"
        rows = conn.execute(query, tuple(params)).fetchall()

        seen = set()
        duplicates_to_delete = []
        for r in rows:
            key = (r["event_id"], r["clean_name"], r["clean_phone"])
            if key in seen:
                duplicates_to_delete.append(r["id"])
            else:
                seen.add(key)
    finally:
        conn.close()

    deleted_count = 0
    for sid in duplicates_to_delete:
        if delete_searcher(sid, owner_id):
            deleted_count += 1
    return deleted_count


def list_duplicate_images(event_id: int) -> list[dict]:
    """Find duplicate images within an event sharing the same content_hash."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, event_id, storage_ref, content_hash, thumbnail_path
            FROM event_images
            WHERE event_id = ? AND content_hash IN (
                SELECT content_hash
                FROM event_images
                WHERE event_id = ?
                GROUP BY content_hash
                HAVING COUNT(*) > 1
            )
            ORDER BY content_hash, id ASC
            """,
            (event_id, event_id),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_all_downloads(owner_id: int) -> list[dict]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                d.id, d.image_id, d.downloaded_at,
                e.id AS event_id, e.name AS event_name,
                s.name AS searcher_name, s.phone AS searcher_phone
            FROM downloads d
            JOIN events e ON e.id = d.event_id
            JOIN searchers s ON s.id = d.searcher_id
            WHERE e.owner_id = ?
            ORDER BY d.downloaded_at DESC
            """,
            (owner_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
