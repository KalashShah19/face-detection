# Project Memory & AI Developer Guidelines (`FaceSearch`)

This file captures critical project-specific knowledge, build rules, architecture invariants, and gotchas that AI assistants and developers should always keep in mind when working on this repository.

---

## 1. Mandatory Rule: Always Rebuild `FaceSearch.exe` After Backend Changes

> Also enforced via `.agents/rules/rebuild-exe.md` (`trigger: always_on`).

Whenever **any Python backend file** is modified (`main.py`, `config.py`, `slugs.py`, `auth/`, `db/`, `face/`, `jobs/`, `routers/`, `storage/`):
1. **Rebuild `FaceSearch.exe` and `_internal/`** using PyInstaller (`onedir` mode, `console=True`) so the standalone executable never drifts behind the Python source.
2. **Swap** the newly built `FaceSearch.exe` and `_internal/` into the project root (`C:\Kalash\Github\face-detection\`).
3. **Clean up** temporary build artifacts: delete `build/`, `dist/`, any temporary `.spec` file, and all `__pycache__/` directories (outside `_internal/` and `.git/`).
4. **Verify from `FaceSearch.exe` directly** (not just via `python main.py`):
   - Check `.\FaceSearch.exe --print-config` outputs `127.0.0.1:8420`.
   - Start `.\FaceSearch.exe`, confirm `/health` returns `{"status": "ok"}`, and test the newly changed behavior end-to-end.

> **Exception**: Pure frontend edits inside `static/` (`*.html`, `theme.css`, `navbar.js`) are served dynamically from disk by `FaceSearch.exe` and do **not** require rebuilding the `.exe`.

---

## 2. Python Environment & PyInstaller Packaging Gotchas

- **Python Interpreter**: `C:\Users\shaha\Python310\python.exe` (Python 3.10.11).
  - Always pass `-B` (`python.exe -B ...`) when running ad-hoc scripts or PyInstaller to avoid generating `__pycache__/` folders.
- **`insightface` & `onnxruntime` Location**:
  - These two packages are **not** installed in global site-packages; they live inside `C:\Kalash\Github\face-detection\_internal\`.
  - At runtime in source mode, `config.py` inserts `_internal/` into `sys.path`.
  - When building with PyInstaller, the `.spec` file **must** add `_internal` to `sys.path` and `pathex`, and use `collect_all("insightface")` + `collect_all("onnxruntime")` so their `.pyd` extensions, `.dll`s, and metadata are bundled into the new `_internal/`.
  - **Never** delete or overwrite `_internal/` before PyInstaller finishes reading from it — build into `dist\FaceSearch\` first, then swap.
- **Exclude Heavy Global Packages**:
  - Global Python 3.10 has large unrelated packages installed (`torch`, `transformers`, `tokenizers`, `safetensors`, `selenium`, `undetected_chromedriver`, `webdriver_manager`, `sympy`, `mpmath`, `sqlalchemy`, `matplotlib`, `pyngrok`, `lxml`, `bs4`).
  - Always exclude them in the PyInstaller spec so the bundle stays ~365 MB (`FaceSearch.exe` ~21 MB + `_internal/` ~344 MB) instead of bloating to 3+ GB.
- **Windows Defender Lock on Swap**:
  - Right after PyInstaller finishes `COLLECT`, Windows Defender may briefly hold a handle on `dist\FaceSearch\_internal`, causing `Move-Item` to throw `Access to the path is denied`. Retrying `Move-Item` a few seconds later succeeds cleanly.
- **Build Time**: A full `--clean` PyInstaller build takes ~7–10 minutes on this machine.

---

## 3. Execution & Runtime Behavior

- **`manage.ps1` Precedence**:
  - `manage.ps1` prefers `C:\Users\shaha\Python310\python.exe main.py` whenever Python and `main.py` are present, and only runs `FaceSearch.exe` when Python/source is absent.
  - Because of this, testing via `manage.ps1 start` does **not** test `FaceSearch.exe`! Always launch `.\FaceSearch.exe` directly when verifying packaged builds.
- **Frozen Path Resolution (`config.py`)**:
  - `_app_root()` returns `Path(sys.executable).parent` when `sys.frozen` is `True`, and `Path(__file__).resolve().parent` in source mode.
  - Therefore `config.yaml`, `static/`, `data/`, `model/`, `logs/`, `vector_store/`, `local_cache/`, and `.session_secret` always live **next to `FaceSearch.exe`** (outside `_internal/`). Do not bundle `static/`, `config.yaml`, or `data/` into `_internal/`.
- **Console Mode**: `FaceSearch.exe` must be built with `console=True` so `--print-config` prints to stdout and `manage.ps1` can redirect stdout/stderr to `logs/server.log` and `logs/server.err.log`.

---

## 4. Architecture Invariants & Things to Keep in Mind

### Face Engine & Parallelism (`face/face_engine.py`, `jobs/worker.py`)
- `FaceModelPool` manages `model_pool_size` (default `3`) `FaceAnalysis` instances for parallel inference across `worker_concurrency` (default `3`) worker threads.
- **Direct Model Loading**: `_create_single_face_app()` loads only `scrfd_10g_bnkps.onnx` (detection) and `glintr100.onnx` (recognition) via `model_zoo.get_model()`, skipping unused landmark/genderage ONNX files (~143 MB) and preventing the harmless `meanshape_68.pkl` lookup error.
- **Staggered Background Preloading**: Creating a new event (`POST /api/events`) or discovering new disk folders (`discover_new_event_folders()`) calls `face_engine.preload_models_async()`, which starts a single background daemon thread (`face-model-preloader`) that loads model instances 1..N sequentially and pushes each into the pool as soon as it finishes — avoiding 3-way CPU/disk thrashing so the first instance is ready in seconds while remaining slots warm up right behind it.
- `_download_lock` protects `snapshot_download("fal/AuraFace-v1")` against download races.
- `acquire()` triggers `preload_async()`, waits cleanly for the first ready model instance, and propagates errors if loading fails (never deadlocks).

### Privacy & Data Hygiene
- **Ephemeral Selfies**: Attendee selfies submitted to `POST /api/public/events/{slug}/search` must be decoded and embedded strictly in memory (`selfie_storage_ref = None`). Never save attendee selfies to disk.
- **Vector Store Consistency**: Any operation that deletes an image or event (single delete, delete-all, folder scan detecting removed files, reconciliation, event delete) must also remove the corresponding face embeddings from `vector_store/{event_id}.npz`.
- **Duplicate Prevention**:
  - Photos are deduplicated by SHA-256 `content_hash` on upload, on folder scan, and on demand via `POST /api/events/{id}/delete-duplicates`.
  - Duplicate searchers can be cleaned via `POST /api/searchers/delete-duplicates`.

### Async Concurrency & Non-Blocking Server (`routers/`, `db/database.py`, `face/face_engine.py`)
- **Never block the FastAPI asyncio event loop**:
  - Pure synchronous routes (DB queries, disk scans, ZIP creation, vector store reads) MUST be declared `def` (so FastAPI automatically runs them in its AnyIO threadpool).
  - `async def` routes (e.g., `submit_search`, `upload_images`, `replace_image`, `create_event`, `update_event_route`, `login`, `register`) MUST offload all CPU/disk/DB work with `await asyncio.to_thread(...)`.
- **SQLite Concurrency**: `db/database.py` enables `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, and `30s` `busy_timeout` so background worker writes never stall HTTP readers.
- **ONNX Runtime Thread Cap**: `face/face_engine.py` sets `SessionOptions.intra_op_num_threads` based on `cpu_count // model_pool_size` (and `inter_op_num_threads = 1`) so parallel workers do not peg 100% CPU and starve HTTP requests.

### Auth & Frontend Conventions
- **Logout Endpoint is `GET`**: `routers/auth_routes.py` defines `@router.get("/logout")` (`GET /api/auth/logout`), **not** `POST`. Keep frontend fetch calls using `GET`.
- **Admin Navbar**: All 6 admin pages (`event.html`, `events.html`, `event_status.html`, `jobs.html`, `reports.html`, `searchers.html`) share `static/navbar.js` and `static/theme.css`. There must be **only one** logout button (`#logout-link.logout-link`), styled red, visible on both desktop and mobile (do not reintroduce `.nav-mobile-logout`).
- **Download Telemetry**: `GET /api/public/images/{id}/original` only records a download when `?download=1` is passed (inline previews record previews). ZIP downloads (`GET`/`POST /api/public/events/{slug}/download-zip`) record a download for each included image.

---

## 5. Testing & Workspace Hygiene Rules

- **Protect Real User Data**: `data/app.db` and `data/events/` (e.g., `data/events/kalash`) contain real user data.
  - When running E2E tests against the live server, always create a uniquely named temporary test owner & test event, read sample images **read-only**, and clean up the test event (`DELETE /api/events/{id}`), test owner row (from `owners` table), temp logs, and `logs/server.pid` in a `finally:` block.
- **Keep the Repo Clean**:
  - Do not leave temporary `.spec` files, `build/`, `dist/`, `_old_exe_backup/`, or `__pycache__/` folders in the project root.
  - Keep one-off test scripts in the agent scratch directory rather than committing them to the repo.
