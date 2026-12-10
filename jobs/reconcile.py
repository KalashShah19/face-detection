"""Periodic reconciliation scheduler (plan Section 5).

`reconcile_event` jobs are what catch drift that nothing else would notice: an original
image file replaced directly on disk outside the app, or a `faces` row left with no
matching vector after a crash between the SQLite commit and the `.npz` file's atomic
replace (plan Section 3b). Nothing about a normal upload/replace flow would ever surface
that on its own, so this module's whole job is to force a periodic look: wake up every
`reconcile_interval_minutes`, first check for entirely new event folders an owner
created directly on disk (jobs.worker.discover_new_event_folders), then ask every known
event to check itself via a `reconcile_event` job (the comparison logic, and the
per-event new-image-file scan, live in jobs/worker.py's reconcile_event_job).
"""

import logging
import threading
import time

from config import settings
from db import database
from jobs.queue import enqueue
from jobs.worker import discover_new_event_folders

log = logging.getLogger("jobs.reconcile")


def start_reconcile_scheduler() -> None:
    thread = threading.Thread(
        target=_run_forever,
        name="reconcile-scheduler",
        daemon=True,
    )
    thread.start()
    log.info(
        "Reconcile scheduler thread started (interval=%s minutes)",
        settings.reconcile_interval_minutes,
    )


def _run_forever() -> None:
    while True:
        time.sleep(settings.reconcile_interval_minutes * 60)

        new_events = discover_new_event_folders()
        if new_events:
            log.info("Discovered %d new event(s) from folders", new_events)

        events = database.list_all_events()
        log.info("Enqueuing reconcile_event for %d event(s)", len(events))
        for event in events:
            enqueue("reconcile_event", event["id"])
