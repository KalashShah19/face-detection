# Project Overview: Face Recognition & Event Photo Distribution System (FaceSearch)

## 1. Executive Summary

**FaceSearch** is an on-premise, privacy-conscious event photography distribution platform powered by deep-learning facial recognition. Built for professional event photographers (e.g., *Shah Abhay Photography*) and event organizers, it allows attendees to instantly locate and download all photos they appear in from large event galleries (often thousands of images) simply by snapping a selfie on their smartphone.

### Key Highlights
- **Zero Cloud Reliance**: Runs entirely locally on your own machine. No photos or biometric data are transmitted to third-party cloud APIs.
- **Accurate & Commercial-Friendly AI**: Powered by **AuraFace-v1** (ArcFace ResNet-100 architecture with Additive Angular Margin Loss via InsightFace & ONNX Runtime).
- **Lightweight Hybrid Architecture**: SQLite for relational metadata combined with custom per-event NumPy (`.npz`) vector stores for fast similarity search.
- **Production-Ready Windows Deployment**: Ships as a portable Windows package (`FaceSearch.exe` + `_internal/`) accompanied by a lightweight PowerShell management suite (`manage.ps1`).
- **Responsive Dark-Themed Web UI**: MongoDB LeafyGreen-inspired mobile-first dark interface (`theme.css`) with glassmorphism, camera capture, scanning animations, and a rich admin dashboard.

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
                     │   (itsdangerous)     │   (Background Tasks)   │
                     └──────────┬───────────┴───────────┬────────────┘
                                │                       │
            ┌───────────────────┼───────────────────────┼───────────────────┐
            ▼                   ▼                       ▼                   ▼
    ┌───────────────┐   ┌───────────────┐       ┌───────────────┐   ┌───────────────┐
    │ SQLite DB     │   │ Event Storage │       │ Vector Stores │   │ InsightFace   │
    │ (data/app.db) │   │ (data/events) │       │ (vector_store)│   │ (AuraFace ONNX)
    └───────────────┘   └───────────────┘       │ (*.npz)       │   │ SCRFD + Glintr│
                                                └───────────────┘   └───────────────┘
```

### Technology Breakdown

| Component | Technology | Role & Purpose |
|---|---|---|
| **Backend Framework** | **FastAPI + Uvicorn** (Python 3.10) | High-performance asynchronous REST API backend. |
| **Face Detection** | **SCRFD** (`scrfd_10g_bnkps.onnx`) | High-speed face detection and 5-point landmark extraction at 640x640 resolution. |
| **Face Recognition** | **AuraFace / ArcFace** (`glintr100.onnx`) | ResNet-100 feature extractor producing 512-dimensional normalized face embeddings. |
| **Vector Indexing** | **NumPy Vector Store** (`.npz` files) | Dense matrix vector storage per event; computes cosine similarity via dot products. |
| **Database** | **SQLite 3** (`data/app.db`) | Relational metadata store for owners, events, images, faces, searchers, and jobs. |
| **Frontend** | **Vanilla HTML5 / CSS3 / ES6 JS** | Fast, responsive, dependency-free UI (uses SweetAlert2 for confirmation dialogs). |
| **Orchestration** | **PowerShell** (`manage.ps1`) | Setup, process supervision (PID tracking), and log redirection. |

---

## 3. Directory Structure

```
c:\Kalash\Github\face-detection\
│
├── FaceSearch.exe               # Compiled executable (PyInstaller onedir entry point)
├── config.yaml                  # Application configuration file
├── manage.ps1                   # Process management script (setup, start, stop, restart, status)
├── run_setup.txt                # Quick command to initialize environment via PowerShell
├── enhancements.txt             # Active feature backlog and improvement notes
├── project.md                   # Complete architectural and technical project documentation
├── .session_secret              # Generated secret key for session cookie signing
│
├── _internal\                   # PyInstaller dependency bundle (DLLs, Python runtime, ONNX libs)
│   ├── python310.dll, cv2, insightface, onnxruntime, numpy, scipy, pydantic, etc.
│
├── data\                        # Persistent data directory
│   ├── app.db                   # Main SQLite database
│   └── events\                  # Event storage root
│       └── <event_name_or_id>\  # Raw original high-res event photographs
│
├── db\                          # Database definition
│   └── schema.sql               # SQLite DDL schema (idempotent CREATE TABLE statements)
│
├── local_cache\                 # Derived asset cache
│   └── thumbnails\              # Generated square thumbnails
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
├── static\                      # Frontend static assets (served by backend)
│   ├── theme.css                # Global LeafyGreen-inspired design system
│   ├── login.html               # Admin/Owner login page
│   ├── register.html            # Admin/Owner account creation
│   ├── events.html              # Event management dashboard (create, edit, scan, delete)
│   ├── event.html               # Single event workspace (photo upload, status grid, share link)
│   ├── search.html              # Public attendee face search portal & photo download lightbox
│   ├── searchers.html           # Admin attendee submission table
│   ├── downloads.html           # Admin photo download logs table
│   ├── reports.html             # Analytics & KPIs (match rates, top photos, download rates)
│   ├── jobs.html                # Background processing task monitor
│   └── event_status.html        # Event status & vector index inspection tool
│
└── vector_store\                # Vector storage directory
    └── <event_id>.npz           # NumPy zipped archive containing embeddings and face_ids
```

---

## 4. Database Schema Deep-Dive (`db/schema.sql`)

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
        string selfie_image_path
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
1. **`owners`**: Stores photographer credentials, password hash & salt, and profile info.
2. **`events`**: High-level event containers with unique `share_slug` (used in attendee public URLs).
3. **`event_images`**: Individual photographs ingested into an event, SHA-256 `content_hash` for duplicate prevention, processing status (`pending`, `processing`, `processed`, `no_faces`, `failed`), and thumbnail reference.
4. **`faces`**: Metadata for every detected face: bounding box `[x, y, w, h]`, detection confidence score `det_score`. (Embeddings themselves live in `.npz` vector stores, aligned by `faces.id`).
5. **`searchers`**: Guest records collecting attendee name, phone number, and selfie storage path.
6. **`search_runs`**: Audit trail of every face-search query executed by an attendee with the matching threshold used (default `0.50`).
7. **`search_results`**: Matched photos for each run with calculated cosine `similarity_score` and link to `matched_face_id`.
8. **`jobs`**: Background job queue records (`image_processing`, `reconciliation`, etc.) with timestamps and error diagnostics.
9. **`downloads`**: Telemetry table logging who downloaded which image and when.

---

## 5. Machine Learning Pipeline & Vector Search

### Ingestion Pipeline
1. **Image Reception**: Photos arrive via multi-file web upload (`POST /api/events/:id/images`) or folder scanning (`POST /api/events/:id/scan-folder`).
2. **Deduplication**: Content hash (SHA-256) is checked against `event_images.content_hash`. Duplicate images are skipped.
3. **Thumbnail Generation**: Pre-scales image to a compact square thumbnail, saved under `local_cache/thumbnails/{event_id}/{image_id}.jpg`.
4. **Detection (SCRFD)**: `FaceAnalysis` detects all faces in the image. Bounding boxes and landmarks are extracted. If no faces are found, status is set to `no_faces`.
5. **Embedding Extraction (GlintR100)**: Extracts a 512-element floating-point vector per face, normalized to unit length ($L_2$ norm = 1.0).
6. **Vector Store Update**: Appends new embeddings to `vector_store/{event_id}.npz` alongside corresponding SQLite `face_ids`.

### Search Pipeline
1. **Selfie Ingestion**: Attendee uploads or snaps a selfie via `search.html`.
2. **Face Extraction**: AuraFace detects the primary face in the selfie and computes its 512-dim unit vector $V_{selfie}$.
3. **Similarity Calculation**:
   The event's embedding matrix $M_{corpus} \in \mathbb{R}^{N \times 512}$ is loaded from `vector_store/{event_id}.npz`.
   Since all vectors are $L_2$-normalized, cosine similarity is computed efficiently via matrix-vector multiplication:
   $$S = M_{corpus} \cdot V_{selfie}$$
4. **Threshold Filtering**:
   Matches where $S_i \ge \text{threshold}$ (default `0.50`) are grouped by `image_id`. If multiple faces in an image match, the maximum similarity score is assigned.
5. **Token Generation & Response**: An ephemeral or signed `searcher_token` (`X-Searcher-Token`) is issued to authorize thumbnail fetching and original photo downloads.

---

## 6. API Reference

### 6.1 Authentication & Owner APIs
| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/auth/register` | Register new owner account (`email`, `password`, `display_name`). |
| `POST` | `/api/auth/login` | Authenticate owner and set signed session cookie. |
| `GET/POST`| `/api/auth/logout` | Clear owner session. |

### 6.2 Event Management APIs
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/events` | List all events owned by current user (with image count, download stats). |
| `POST` | `/api/events` | Create new event (`name`, `event_date`). |
| `GET` | `/api/events/{id}` | Get event details, share URL, and folder path. |
| `PUT` | `/api/events/{id}` | Update event name or date. |
| `DELETE`| `/api/events/{id}` | Delete event, associated photos, database rows, and vector stores. |
| `GET` | `/api/events/{id}/share` | Retrieve or generate public share link for event. |
| `GET` | `/api/events/storage-root`| Returns disk storage root path (e.g., `data/events`). |
| `POST` | `/api/events/scan-folders`| Discovers new subfolders placed directly on disk and converts them into events. |
| `POST` | `/api/events/{id}/scan-folder` | Scans event folder on disk for newly dropped images and queues them for processing. |
| `GET` | `/api/events/{id}/images` | List all images belonging to an event. |
| `POST` | `/api/events/{id}/images` | Multi-part upload of new photos into an event. |
| `GET` | `/api/events/{id}/images/{img_id}/status` | Poll image processing status (`pending`, `processed`, `failed`). |
| `GET` | `/api/events/{id}/images/{img_id}/thumbnail` | Fetch generated thumbnail. |

### 6.3 Public Attendee APIs
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/events/{slug}` | Serves `search.html` for the given event slug. |
| `GET` | `/api/public/events/{slug}` | Returns public event title and date. |
| `POST` | `/api/public/events/{slug}/search` | Submits attendee selfie (`name`, `phone`, `selfie`), runs face search, returns matches and `searcher_token`. |
| `GET` | `/api/public/search-runs/{run_id}/results` | Restores previous search results using `X-Searcher-Token`. |
| `GET` | `/api/public/images/{img_id}/thumbnail` | Serves thumbnail to authenticated searcher. |
| `GET` | `/api/public/images/{img_id}/original` | Downloads original high-res photo (`?download=1` triggers download telemetry). |

### 6.4 Monitoring & Admin APIs
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/searchers` | Returns attendee submissions with match counts and download counts. |
| `GET` | `/api/downloads` | Returns granular download log entries. |
| `GET` | `/api/reports` | Returns aggregate KPIs: total searches, success rate, download conversion, top-matched photos. |
| `GET` | `/api/jobs` | Returns background job statuses, timestamps, and error messages. |
| `GET` | `/api/vector-stores` | Returns vector store stats (vector count, dimension, file size, status). |

---

## 7. Configuration Reference (`config.yaml`)

```yaml
server:
  host: 127.0.0.1                     # Localhost bind address
  port: 8420                          # Internal FastAPI server port

storage:
  backend: local                      # Storage backend: 'local' (future: 'google_drive')
  local:
    root: data/events                 # Directory where event image folders live

paths:
  db_path: data/app.db                # SQLite database path
  vector_store_dir: vector_store      # Vector index files
  model_cache_dir: model              # Model weights storage
  thumbnail_dir: local_cache/thumbnails # Cached thumbnails
  session_secret_file: .session_secret # Auth secret key file

face_matching:
  default_threshold: 0.50             # Cosine similarity cut-off for a face match
  detection_size: 640                 # Detection input resolution (square)

jobs:
  reconcile_interval_minutes: 15      # Periodic disk-to-database reconciliation

logging:
  level: INFO
  log_dir: logs
```

---

## 8. Management & Operations (`manage.ps1`)

The application is controlled using `manage.ps1`:

| Command | Action |
|---|---|
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 setup` | Prepares directory structure and installs dependencies. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 start` | Starts background server process (`FaceSearch.exe` or `python main.py`), redirects stdout/stderr to `logs/`, writes `server.pid`, and polls `/health` until ready. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 stop` | Gracefully terminates backend process via PID file. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 restart` | Performs atomic stop followed by start. |
| `powershell -ExecutionPolicy Bypass -File .\manage.ps1 status` | Checks process liveness and reports URLs. |

---

## 9. Backlog & Planned Enhancements (`enhancements.txt`)

The following improvements are tracked in `enhancements.txt` for upcoming work:

| # | Item | Description & Technical Impact |
|---|---|---|
| 1 | **"Download All" Button for Searchers** | Allow attendees to download a zip archive or batch-download all matched photos at once from `search.html`. |
| 2 | **Accurate Download Telemetry** | Record download events strictly when the individual "Download" or "Download All" buttons are triggered, preventing duplicate or accidental download counts. |
| 3 | **Remove Downloads Table Page** | Deprecate and remove `downloads.html` and its navigation links across all admin templates (`events.html`, `jobs.html`, `reports.html`, etc.). |
| 4 | **Add Image Previews in Reports** | Add a visual thumbnail column in `reports.html` under the "Most-Matched Photos" table. |
| 5 | **Optimization & Parallelism** | Batch face detection/extraction or support multi-threaded / concurrent inference workers to accelerate ingestion of large photo sets. |
| 6 | **Dynamic Link Sharing Fix** | Fix URL construction for share links to ensure proper routing across different network interfaces and domains. |
| 7 | **More Tiles on Large Screens** | Expand responsive CSS grid breakpoints in `theme.css` / `search.html` to show more photo columns on desktop and 4K displays. |
| 8 | **"View All Photos" Button for Searchers** | Provide an optional button on `search.html` allowing attendees to browse the entire event album if enabled by the owner. |
| 9 | **Clipboard Copy Compatibility** | Ensure clipboard copy functionality works gracefully across various browser security policies. |
| 10 | **Shah Abhay Photography Branding** | Integrate custom photography studio branding, logos, and footer credits. |
| 11 | **Privacy: Ephemeral Selfie Storage** | Refrain from persisting attendee selfie files in `data/`; process embeddings in memory and delete temporary files immediately. |
| 12 | **Vector Store Pruning on Image Deletion** | When images are deleted from disk or database, prune the corresponding embeddings from the `.npz` vector store to prevent ghost matches. |

---

## 10. Operational Considerations & Development Mode Note

- **Packaging vs. Source Execution**: The repository contains the compiled distribution (`FaceSearch.exe` and `_internal/`). `manage.ps1` checks for `FaceSearch.exe` first; if absent, it falls back to Python execution via `venv\Scripts\python.exe main.py`.
- **Modifying Backend vs Frontend**:
  - Frontend edits (`static/*.html`, `static/theme.css`) take effect immediately on reload because static files are served dynamically.
  - Backend modifications (API routes, matching algorithms, storage handlers) require working with the Python source files or rebuilding the executable bundle if packaging is required.
