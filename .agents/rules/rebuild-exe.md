---
trigger: always_on
---

# Always Rebuild `FaceSearch.exe` After Project Changes

Whenever any code changes are made in this project (especially Python backend files in `main.py`, `config.py`, `slugs.py`, `auth/`, `db/`, `face/`, `jobs/`, `routers/`, `storage/`):

1. **Rebuild `FaceSearch.exe` and `_internal/`** using PyInstaller (`onedir` mode, `console=True`) with `C:\Users\shaha\Python310\python.exe -B -m PyInstaller --noconfirm --clean` using a temporary `.spec` file (passing existing `_internal/` in `pathex` so `insightface` and `onnxruntime` are collected, and excluding heavy unrelated global packages like `torch`, `transformers`, `selenium`, etc.).
2. **Swap the newly built `FaceSearch.exe` and `_internal/`** into the project root (`C:\Kalash\Github\face-detection\`).
3. **Clean up build artifacts**: remove `build/`, `dist/`, any temporary `.spec` file, and any `__pycache__/` directories.
4. **Verify** the rebuilt `FaceSearch.exe` starts cleanly (`--print-config` and `/health`) and that the new changes work when running from `FaceSearch.exe`.
