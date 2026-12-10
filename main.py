import sys

if "--print-config" in sys.argv:
    from config import settings
    print(f"{settings.server_host}:{settings.server_port}")
    sys.exit(0)

import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from auth.owner_auth import get_session_secret
from config import settings
from db import database
from jobs.reconcile import start_reconcile_scheduler
from jobs.worker import start_worker_thread
from routers import auth_routes, event_routes, monitoring_routes, public_routes

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    import os
    pid_file = settings.root / "logs" / "server.pid"
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(os.getpid()), encoding="ascii")
    except Exception:
        pass

    database.init_db()
    start_worker_thread()
    start_reconcile_scheduler()

    server_url = f"http://127.0.0.1:{settings.server_port}"

    banner_lines = [
        "",
        "=" * 68,
        "  SHAH ABHAY PHOTOGRAPHY - SERVER IS READY & RUNNING!",
        "  " + "-" * 64,
        f"  * URL: {server_url}",
        "=" * 68,
        "",
    ]
    print("\n".join(banner_lines), flush=True)

    log.info("Server Ready: URL -> %s", server_url)

    try:
        yield
    finally:
        try:
            if pid_file.exists() and pid_file.read_text(encoding="ascii").strip() == str(os.getpid()):
                pid_file.unlink(missing_ok=True)
        except Exception:
            pass


app = FastAPI(title="Shah Abhay Photography", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=get_session_secret())

app.include_router(auth_routes.router)
app.include_router(event_routes.router)
app.include_router(public_routes.router)
app.include_router(monitoring_routes.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/")
async def root():
    return FileResponse(str(settings.static_dir / "index.html"))


# Static files: must be last so API routes take precedence
app.mount("/", StaticFiles(directory=str(settings.static_dir)), name="static")


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=settings.server_host,
        port=settings.server_port,
        http="h11",
    )
