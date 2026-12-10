-- Relational schema for the face-recognition app. Face embeddings themselves
-- live outside SQLite, in one .npz vector-store file per event (see
-- face/vector_store.py) -- the `faces` table below stores only metadata,
-- keyed by `faces.id`, that the .npz file's `face_ids` array aligns against.
--
-- All CREATE statements are idempotent (IF NOT EXISTS) so init_db() can be
-- called on every app startup without special-casing first run.

CREATE TABLE IF NOT EXISTS owners (
    id INTEGER PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    display_name TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES owners(id),
    name TEXT NOT NULL,
    event_date TEXT NOT NULL,
    share_slug TEXT UNIQUE NOT NULL,
    storage_container_ref TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_images (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    storage_ref TEXT,
    content_hash TEXT NOT NULL,
    thumbnail_path TEXT,
    face_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- bbox is JSON text "[x, y, w, h]"
CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY,
    image_id INTEGER NOT NULL REFERENCES event_images(id),
    event_id INTEGER NOT NULL REFERENCES events(id),
    bbox TEXT NOT NULL,
    det_score REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS searchers (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    selfie_image_path TEXT,
    submitted_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_runs (
    id INTEGER PRIMARY KEY,
    searcher_id INTEGER NOT NULL REFERENCES searchers(id),
    event_id INTEGER NOT NULL REFERENCES events(id),
    threshold_used REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_results (
    id INTEGER PRIMARY KEY,
    search_run_id INTEGER NOT NULL REFERENCES search_runs(id),
    image_id INTEGER NOT NULL REFERENCES event_images(id),
    similarity_score REAL NOT NULL,
    matched_face_id INTEGER REFERENCES faces(id)
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    job_type TEXT NOT NULL,
    event_id INTEGER NOT NULL REFERENCES events(id),
    image_id INTEGER REFERENCES event_images(id),
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS downloads (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    image_id INTEGER NOT NULL REFERENCES event_images(id),
    searcher_id INTEGER NOT NULL REFERENCES searchers(id),
    downloaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS previews (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id),
    image_id INTEGER NOT NULL REFERENCES event_images(id),
    searcher_id INTEGER NOT NULL REFERENCES searchers(id),
    previewed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_event_images_event_id ON event_images(event_id);
CREATE INDEX IF NOT EXISTS idx_faces_event_id ON faces(event_id);
CREATE INDEX IF NOT EXISTS idx_faces_image_id ON faces(image_id);
CREATE INDEX IF NOT EXISTS idx_jobs_event_id ON jobs(event_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_downloads_event_id ON downloads(event_id);
CREATE INDEX IF NOT EXISTS idx_previews_event_id ON previews(event_id);
CREATE INDEX IF NOT EXISTS idx_previews_searcher_id ON previews(searcher_id);
CREATE INDEX IF NOT EXISTS idx_previews_image_id ON previews(image_id);

