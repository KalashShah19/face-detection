from db import database


def enqueue(job_type: str, event_id: int, image_id: int | None = None) -> int:
    return database.create_job(job_type, event_id, image_id)
