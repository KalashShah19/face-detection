# Project Overview: Face Recognition & Event Photo Distribution System (FaceSearch)

## 1. Executive Summary

**FaceSearch** is an on-premise, privacy-conscious event photography distribution platform powered by deep-learning facial recognition. Built for professional event photographers (*Shah Abhay Photography*) and event organizers, it allows attendees to instantly locate and download all photos they appear in from large event galleries (often thousands of images) simply by snapping a selfie on their smartphone.

### Key Highlights
- **Zero Cloud Reliance**: Runs entirely locally on your own machine. No photos or biometric data are transmitted to third-party cloud APIs, and attendee selfies are processed strictly in memory (never saved to disk).
- **Accurate & Commercial-Friendly AI**: Powered by **AuraFace-v1** (ArcFace ResNet-100 architecture with Additive Angular Margin Loss via InsightFace & ONNX Runtime) with multi-instance parallel model hosting and background preloading.
- **Lightweight Hybrid Architecture**: SQLite for relational metadata combined with custom per-event NumPy (`.npz`) vector stores for fast similarity search.
- **Production-Ready Windows Deployment**: Ships as a portable Windows package (`FaceSearch.exe` + `_internal/`) accompanied by a lightweight PowerShell management suite (`manage.ps1`).
- **Responsive Dark-Themed Web UI**: MongoDB LeafyGreen-inspired mobile-first dark interface (`theme.css`) with glassmorphism, camera capture, scanning animations, ZIP bulk downloads, and a rich admin dashboard.

---

## 2. System Architecture & Technology Stack

```
                     ┌───────────────────────────────────────────────┐
                     │          Clients (Browser / Mobile)           │
                     └──────────────────────┬────────────────────────┘
                                            │ HTTP (Port 8420)
                                            ▼
                     ┌───────────────────────────────────────────────┐
                     │           FastAPI / Uvicorn Backend           │
                     │          (Packaged in FaceSearch.exe)         │
                     ├──────────────────────┬────────────────────────┤
                     │   Auth & Sessions    │   Jobs & Processing    │
                     │   (itsdangerous)     │ (3 Parallel Workers)   │
                     └──────────┬───────────┴───────────┬────────────┘
                                │                       │
            ┌───────────────────┼───────────────────────┼───────────────────┐
            ▼                   ▼                       ▼                   ▼
    ┌───────────────┐   ┌───────────────┐       ┌───────────────┐   ┌───────────────┐
    │ SQLite DB     │   │ Event Storage │       │ Vector Stores │   │ InsightFace   │
    │ (data/app.db) │   │ (data/events) │       │ (vector_store)│   │ (AuraFace ONNX)
    └───────────────┘   └───────────────┘       │ (*.npz)       │   │ 3-Model Pool  │
                                                └───────────────┘   └───────────────┘
```

### Technology Breakdown

| Component | Technology | Role & Purpose |
|---|---|---|
| **Backend Framework** | **FastAPI + Uvicorn** (Python 3.10) | High-performance asynchronous REST API backend. |
| **Face Detection** | **SCRFD** (`scrfd_10g_bnkps.onnx`) | High-speed face detection and 5-point landmark extraction at 640×640 resolution. |
| **Face Recognition** | **AuraFace / ArcFace** (`glintr100.onnx`) | ResNet-100 feature extractor producing 512-dimensional normalized face embeddings. |
| **Model Hosting** | **`FaceModelPool`** (`face/face_engine.py`) | Thread-safe pool of parallel `FaceAnalysis` instances with non-blocking background preloading on new folder creation. |
| **Vector Indexing** | **NumPy Vector Store** (`.npz` files) | Dense matrix vector storage per event; computes cosine similarity via dot products with automatic pruning on deletion. |
| **Database** | **SQLite 3** (`data/app.db`) | Relational metadata store for owners, events, images, faces, searchers, downloads, and jobs. |
| **Frontend** | **Vanilla HTML5 / CSS3 / ES6 JS** | Fast, responsive, dependency-free UI (uses SweetAlert2 for confirmation dialogs). |
| **Orchestration** | **PowerShell** (`manage.ps1`) | Setup, process supervision (PID tracking), and log redirection. |

---

## 3. Directory Structure

```
c:\Kalash\Github\face-detection\
│
├── FaceSearch.exe               # Compiled executable (PyInstaller onedir entry point)
├── main.py                      # FastAPI app entry point & Uvicorn runner
├── config.py                    # Configuration loader (supports frozen exe & source mode)
├── config.yaml                  # Application configuration file
├── slugs.py                     # Unique event share-slug generator
├── requirements.txt             # Python dependencies
├── manage.ps1                   # Process management script (setup, start, stop, restart, status)
├── cmds.txt                     # Quick-reference commands (server start, cloudflared tunnel)
├── enhancements.txt             # Future enhancements & feature roadmap
├── project.md                   # Complete architectural and technical project documentation
├── memory.md                    # Developer & AI agent memory / conventions / build gotchas
├── .session_secret              # Generated secret key for session cookie signing
│
├── .agents\rules\               # Workspace AI rules (auto-rebuild FaceSearch.exe rule)
│   └── rebuild-exe.md
│
├── _internal\                   # PyInstaller dependency bundle (DLLs, Python runtime, ONNX libs)
│   └── python310.dll, cv2, insightface, onnxruntime, numpy, scipy, pydantic, etc.
│
├── auth\                        # Owner session auth & searcher token signing
│   ├── owner_auth.py
│   └── searcher_auth.py
│
├── db\                          # SQLite schema and query layer
│   └── database.py
│
├── face\                        # Face detection, model pool, similarity & vector store
│   ├── face_engine.py
│   ├── similarity.py
│   └── vector_store.py
│
├── jobs\                        # Parallel background worker, queue & reconciliation scheduler
│   ├── queue.py
│   ├── reconcile.py
│   └── worker.py
│
├── routers\                     # FastAPI route modules
│   ├── auth_routes.py
│   ├── event_routes.py
│   ├── monitoring_routes.py
│   └── public_routes.py
│
├── storage\                     # Storage backend abstraction (local filesystem)
│   ├── base.py
│   └── local_storage.py
│
├── data\                        # Persistent data directory
│   ├── app.db                   # Main SQLite database
│   └── events\                  # Event storage root
│       └── <event_slug>\        # Raw original high-res event photographs
│
├── local_cache\                 # Derived asset cache
│   └── thumbnails\              # Generated thumbnails
│       └── <event_id>\          # Thumbnails named after image ID (e.g., 10.jpg)
│
├── logs\                        # Runtime logs
│   ├── server.log               # Standard output from backend
│   ├── server.err.log           # Standard error from backend
│   └── server.pid               # Active process ID file
│
├── model\                       # Neural network models
│   └── auraface\
│       ├── scrfd_10g_bnkps.onnx # SCRFD 10G face detector model
│       ├── glintr100.onnx       # GlintR100 ArcFace embedding model (512-dim)
│       ├── 2d106det.onnx        # 2D 106-point facial landmark detector
│       ├── 1k3d68.onnx          # 3D facial landmark model
│       ├── genderage.onnx       # Gender & age attribute estimation model
│       └── README.md            # AuraFace model card and benchmark documentation
│
├── static\                      # Frontend static assets (served dynamically from disk)
│   ├── theme.css                # Global LeafyGreen-inspired design system
│   ├── navbar.js                # Shared admin navbar toggle & logout handler
│   ├── index.html               # Landing / studio homepage
│   ├── login.html               # Admin/Owner login page
│   ├── register.html            # Admin/Owner account creation
│   ├── events.html              # Event management dashboard (create, edit, scan, delete)
│   ├── event.html               # Single event workspace (upload, dedup, status grid, share link)
│   ├── search.html              # Public attendee face search portal, full gallery & ZIP download
│   ├── searchers.html           # Admin attendee table (with duplicate searcher cleanup)
│   ├── downloads.html           # Legacy downloads page (deprecated from nav)
│   ├── reports.html             # Analytics & KPIs (match rates, top photos with previews, downloads)
│   ├── jobs.html                # Background processing task monitor
│   ├── event_status.html        # Event status & vector index inspection tool
│   └── vector_stores.html       # Redirect / alias to event status
│
└── vector_store\                # Vector storage directory
    └── <event_id>.npz           # NumPy zipped archive containing embeddings and face_ids
```

---

## 4. Database Schema Deep-Dive (`db/database.py`)

The database is built on SQLite 3 with foreign key relationships and index optimizations.

```mermaid
erDiagram
    OWNERS ||--o{ EVENTS : owns
    EVENTS ||--o{ EVENT_IMAGES : contains
    EVENTS ||--o{ SEARCHERS : has
    EVENTS ||--o{ SEARCH_RUNS : scopes
    EVENTS ||--o{ JOBS : tracks
    EVENTS ||--o{ DOWNLOADS : records
    EVENT_IMAGES ||--o{ FACES : extracts
    EVENT_IMAGES ||--o{ SEARCH_RESULTS : matches
    EVENT_IMAGES ||--o{ DOWNLOADS : downloaded
    SEARCHERS ||--o{ SEARCH_RUNS : triggers
    SEARCHERS ||--o{ DOWNLOADS : performs
    SEARCH_RUNS ||--o{ SEARCH_RESULTS : yields
    FACES ||--o{ SEARCH_RESULTS : references

    OWNERS {
        int id PK
        string email UK
        string password_hash
        string password_salt
        string display_name
        string created_at
    }

    EVENTS {
        int id PK
        int owner_id FK
        string name
        string event_date
        string share_slug UK
        string storage_container_ref
        string created_at
    }

    EVENT_IMAGES {
        int id PK
        int event_id FK
        string storage_ref
        string content_hash
        string thumbnail_path
        int face_count
        string status
        string uploaded_at
        string updated_at
    }

    FACES {
        int id PK
        int image_id FK
        int event_id FK
        string bbox
        float det_score
        string created_at
    }

    SEARCHERS {
        int id PK
        int event_id FK
        string name
        string phone
        string selfie_storage_ref
        string submitted_at
    }

    SEARCH_RUNS {
        int id PK
        int searcher_id FK
        int event_id FK
        float threshold_used
        string created_at
    }

    SEARCH_RESULTS {
        int id PK
        int search_run_id FK
        int image_id FK
        float similarity_score
        int matched_face_id FK
    }

    JOBS {
        int id PK
        string job_type
        int event_id FK
        int image_id FK
        string status
        string error_message
        string created_at
        string started_at
        string finished_at
    }

    DOWNLOADS {
        int id PK
        int event_id FK
        int image_id FK
        int searcher_id FK
        string downloaded_at
    }
```

### Table Breakdown
1. **`owners`**: Photographer credentials, PBKDF2/salted password hash, and profile info.
2. **`events`**: Event containers with unique `share_slug` (used in public URLs `/events/{share_slug}`).
3. **`event_images`**: Event photographs, SHA-256 `content_hash` for duplicate detection, processing status (`pending`, `processing`, `processed`, `no_faces`, `failed`), and thumbnail path.
4. **`faces`**: Metadata for every detected face: bounding box `[x, y, w, h]` and confidence score `det_score` (embeddings live in `.npz` vector stores aligned by `faces.id`).
5. **`searchers`**: Attendee records (`name`, `phone`); `selfie_storage_ref` is kept `NULL` because selfies are processed in memory only.
6. **`search_runs`**: Audit trail of every face-search query executed by an attendee with the matching threshold used (default `0.50`).
7. **`search_results`**: Matched photos for each run with cosine `similarity_score` and `matched_face_id`.
8. **`jobs`**: Background job queue records (`process_image`, `reembed_image`, `reconcile_event`) with timestamps and error diagnostics.
9. **`downloads`**: Telemetry table logging actual photo downloads (single download or ZIP bulk download), separate from inline previews.

---

## 5. Machine Learning Pipeline & Vector Search

### Parallel Model Hosting & Staggered Background Preloading
- `FaceModelPool` (`face/face_engine.py`) hosts `model_pool_size` (default `3`) independent `FaceAnalysis` (AuraFace) instances so multiple worker threads run ONNX inference concurrently without lock contention.
- `_create_single_face_app()` loads only the two required ONNX models (`scrfd_10g_bnkps.onnx` and `glintr100.onnx`), skipping unused landmark/genderage ONNX files (~143 MB) for faster startup and lower memory usage.
- Whenever a new event folder is created (`POST /api/events`) or discovered on disk (`discover_new_event_folders()`), `face_engine.preload_models_async()` starts a background daemon thread (`face-model-preloader`) that loads model instances 1..N sequentially without blocking HTTP requests — making the first instance available quickly without 3-way CPU thrashing while warming up the remaining pool slots right behind it.
- A thread lock guards HuggingFace weight downloads (`snapshot_download`) so parallel loader threads never race on a cold cache.

### Ingestion Pipeline
1. **Image Reception**: Photos arrive via multi-file web upload (`POST /api/events/{id}/images`) or disk folder scanning (`POST /api/events/{id}/scan-folder`).
2. **Deduplication**: SHA-256 `content_hash` is checked against `event_images` and on-disk files. Duplicate uploads are skipped, and duplicate disk copies can be purged during scans or via `POST /api/events/{id}/delete-duplicates`.
3. **Batched Parallel Workers**: `worker_concurrency` (default `3`) background threads claim batches of `batch_size` (default `8`) jobs, generate resized JPEG thumbnails (`local_cache/thumbnails/{event_id}/{image_id}.jpg`), run SCRFD detection + GlintR100 512-dim embedding extraction, and flush vectors per event in a single `.npz` write.
4. **Vector Store Pruning**: Deleting images, deleting events, or removing files from disk (detected on scan/reconciliation) automatically prunes orphaned face embeddings from `vector_store/{event_id}.npz`.

### Search Pipeline
1. **In-Memory Selfie Ingestion**: Attendee uploads or snaps a selfie via `search.html`. Image bytes are decoded strictly in memory and never written to disk.
2. **Face Extraction**: AuraFace detects the primary face (largest bounding box area, tie-broken by detection score) and computes its 512-dim unit vector $V_{\text{selfie}}$.
3. **Similarity Calculation**:
   The event's embedding matrix $M_{\text{corpus}} \in \mathbb{R}^{N \times 512}$ is loaded from `vector_store/{event_id}.npz`. Since all vectors are $L_2$-normalized, cosine similarity is computed via matrix-vector dot product:
   $$S = M_{\text{corpus}} \cdot V_{\text{selfie}}$$
4. **Threshold Filtering**: Matches where $S_i \ge \text{threshold}$ (default `0.50`) are deduplicated per `image_id` keeping the highest similarity score.
5. **Token & Downloads**: A signed `searcher_token` (`X-Searcher-Token`) is returned, authorizing thumbnail access, full-gallery viewing, individual downloads, and ZIP bulk downloads.

---

## 6. API Reference

### 6.1 Authentication & Owner APIs (`/api/auth`)
| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/auth/register` | Register new owner account (`email`, `password`, `display_name`). |
| `POST` | `/api/auth/login` | Authenticate owner and set signed session cookie. |
| `GET` | `/api/auth/me` | Return currently authenticated owner profile. |
| `GET` | `/api/auth/logout` | Clear owner session cookie. |

### 6.2 Event & Photo Management APIs (`/api/events`)
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/events` | Discover new folders and list all events owned by current user. |
| `POST` | `/api/events` | Create new event (`name`, `event_date`), create folder, and start parallel background model preloading. |
| `GET` | `/api/events/storage-root` | Return disk storage root path (`data/events`). |
| `POST` | `/api/events/scan-folders` | Discover new disk subfolders and scan all events for new/deleted images. |
| `GET` | `/api/events/{id}` | Get event details, folder path, and trigger folder scan. |
| `PUT` | `/api/events/{id}` | Update event name or date. |
| `DELETE` | `/api/events/{id}` | Cascade-delete event, folder, thumbnails, DB rows, and vector store. |
| `POST` | `/api/events/{id}/scan-folder` | Scan event folder for new images, deleted files, and disk duplicates. |
| `POST` | `/api/events/{id}/delete-duplicates` | Detect and remove duplicate photos in an event (DB & disk). |
| `GET` | `/api/events/{id}/images` | List all images belonging to an event. |
| `POST` | `/api/events/{id}/images` | Multi-part photo upload with SHA-256 deduplication. |
| `PUT` | `/api/events/{id}/images/{img_id}` | Replace an existing image and enqueue `reembed_image`. |
| `DELETE` | `/api/events/{id}/images/{img_id}` | Delete single image, thumbnail, disk file, DB rows, and face vectors. |
| `DELETE` | `/api/events/{id}/images` | Delete all images and clear the event's vector store. |
| `GET` | `/api/events/{id}/images/{img_id}/status` | Poll image processing status (`pending`, `processed`, `no_faces`, `failed`) and face count. |
| `GET` | `/api/events/{id}/images/{img_id}/thumbnail` | Fetch generated thumbnail (owner auth). |

### 6.3 Public Attendee APIs
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/events/{slug}` | Serve `search.html` for the given event slug. |
| `GET` | `/api/public/events/{slug}` | Return public event title and date. |
| `POST` | `/api/public/events/{slug}/search` | Submit attendee selfie (`name`, `phone`, `selfie`), run face search in memory, return matches and `searcher_token`. |
| `GET` | `/api/public/search-runs/{run_id}/results` | Restore previous search results using `X-Searcher-Token` (403 for other searchers). |
| `GET` | `/api/public/events/{slug}/images` | List all processed event images for full-gallery browsing (`X-Searcher-Token`). |
| `GET` | `/api/public/images/{img_id}/thumbnail` | Serve thumbnail to authenticated searcher. |
| `GET` | `/api/public/images/{img_id}/original` | Serve original photo (`?download=1` sets `attachment` and records download telemetry; default records preview). |
| `GET` / `POST` | `/api/public/events/{slug}/download-zip` | Stream a `.zip` archive of matched or selected photos (`run_id` or `image_ids`) and record download telemetry. |

### 6.4 Monitoring & Admin APIs (`/api`)
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/searchers` | List attendee submissions with match and download counts. |
| `DELETE` | `/api/searchers/{id}` | Delete an individual searcher record. |
| `POST` | `/api/searchers/delete-duplicates` | Remove duplicate searcher entries (optional `?event_id=` filter). |
| `GET` | `/api/downloads` | Return granular download log entries. |
| `GET` | `/api/reports` | Return aggregate KPIs (`totals`, `per_event`, `top_images`). |
| `GET` | `/api/jobs` | Return background job statuses, timestamps, and error messages. |
| `GET` | `/api/event-status` / `/api/vector-stores` | Return per-event vector store stats and processing status. |
| `GET` | `/health` | Health check endpoint (`{"status": "ok"}`). |

---

## 7. Configuration Reference (`config.yaml`)

```yaml
server:
  host: 127.0.0.1                       # Localhost bind address
  port: 8420                            # Internal FastAPI server port

storage:
  backend: local                        # Storage backend: 'local' (future: 'google_drive')
  local:
    root: data/events                   # Directory where event image folders live

paths:
  db_path: data/app.db                  # SQLite database path
  vector_store_dir: vector_store        # Vector index files
  model_cache_dir: model                # Model weights storage
  thumbnail_dir: local_cache/thumbnails # Cached thumbnails
  session_secret_file: .session_secret  # Auth secret key file

face_matching:
  default_threshold: 0.50               # Cosine similarity cut-off for a face match
  detection_size: 640                   # Detection input resolution (square)

jobs:
  reconcile_interval_minutes: 15        # Periodic disk-to-database reconciliation
  worker_concurrency: 3                 # Parallel image-processing worker threads
  model_pool_size: 3                    # Hosted InsightFace model instances for parallel inference
  batch_size: 8                         # Jobs claimed and processed per worker batch

logging:
  level: INFO
  log_dir: logs
```

---

## 8. Management & Operations (`manage.ps1`)

The application is controlled using `manage.ps1`:

| Command | Action |
|---|---|
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 setup` | Prepares directory structure and installs dependencies (skipped if packaged `.exe` is present). |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 start` | Starts background server process, redirects stdout/stderr to `logs/`, writes `server.pid`, and polls `/health` until ready. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 stop` | Terminates backend process via PID file. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 restart` | Performs stop followed by start. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 status` | Checks process liveness and reports URLs. |

---

## 9. Implemented Enhancements & Roadmap

All core enhancements from the initial roadmap have been implemented:
- **"Download All" ZIP Downloads**: `GET`/`POST /api/public/events/{slug}/download-zip` for downloading matched or selected photos in one ZIP archive.
- **Accurate Download Telemetry**: Separate preview vs. download tracking (`?download=1` and ZIP downloads).
- **Parallel Processing & Background Model Preloading**: 3 parallel worker threads, 3-instance `FaceModelPool`, batched vector flushes, and automatic parallel background model preloading when new event folders are created or discovered.
- **Full Event Gallery View**: Attendees can browse all event photos via `/api/public/events/{slug}/images`.
- **Privacy (Ephemeral Selfies)**: Attendee selfies are processed strictly in memory and never saved to disk.
- **Vector Store Pruning**: Deleted images and events automatically clean up `.npz` embeddings.
- **Duplicate Cleanup**: Upload-time deduplication, `POST /api/events/{id}/delete-duplicates` for duplicate photos, and `POST /api/searchers/delete-duplicates` for duplicate searchers.
- **Admin UI Polish**: Image previews in Reports, studio branding (*Shah Abhay Photography*), responsive desktop grids, and a single red Logout button in the admin navbar.

Future roadmap items are tracked in `enhancements.txt`.

---

## 10. Operational Considerations & Building `FaceSearch.exe`

- **Source vs. Packaged Execution**:
  - `manage.ps1` uses `python main.py` when both a Python interpreter and `main.py` are present, and falls back to `FaceSearch.exe` when running standalone/packaged.
  - To test the packaged executable specifically, launch `.\FaceSearch.exe` directly.
- **Frontend vs. Backend Changes**:
  - Frontend edits (`static/*.html`, `static/theme.css`, `static/navbar.js`) take effect immediately on browser reload because `static/` is served dynamically from disk.
  - Backend Python changes require rebuilding `FaceSearch.exe` and `_internal/` via PyInstaller (`onedir` mode) so the packaged executable stays in sync. See `memory.md` and `.agents/rules/rebuild-exe.md` for the exact build procedure and rules.
