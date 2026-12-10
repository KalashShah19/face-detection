"""Shared slug generation -- used both when an owner creates an event via the web UI
and when the background scanner auto-creates an event from a folder it discovered on
disk, so the two paths can't drift into different slugging behavior.
"""
import re
from db import database


def make_unique_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:50] or "event"
    slug = base
    n = 2
    while database.get_event_by_slug(slug) is not None:
        slug = f"{base}-{n}"
        n += 1
    return slug
