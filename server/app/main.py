import asyncio
import contextlib
import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path

import redis
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.admin_api import router as admin_router
from app.auth import authenticate_admin
from app.catalog import list_titles, scan_catalog
from app.clock import MOSCOW
from app.config import (
    ADMIN_PASSWORD,
    BRANDING_DIR,
    CATALOG_DIR,
    DUMP_INTERVAL_SEC,
    HLS_DIR,
    PORT,
    PUBLIC_BASE_URL,
    REDIS_HOST,
    REDIS_PORT,
)
from app.db import apply_schema, schema_ready, transaction, wait_for_mysql
from app.dumps import dump_mysql, dump_mysql_path, ensure_state_dirs, restore_mysql, should_restore
from app.guide import load_guide
from app.host_stats import note_served, snapshot
from app.playout import playout

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")

started_at = time.time()
dump_lock = threading.Lock()
last_dump_at: float | None = None
last_dump_error: str | None = None
redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
ADMIN_HTML = Path(__file__).with_name("admin.html")
ONAIR_KEY = "onair"
GUIDE_KEY = "guide:public"


def wait_for_redis(attempts: int = 60, pause_sec: float = 1.0) -> None:
    last_error = None
    for _ in range(attempts):
        try:
            if redis_client.ping():
                return
        except Exception as error:
            last_error = error
            time.sleep(pause_sec)
    raise RuntimeError(f"Redis is not reachable at {REDIS_HOST}:{REDIS_PORT}") from last_error


def write_dumps() -> None:
    global last_dump_at, last_dump_error
    with dump_lock:
        try:
            dump_mysql()
            redis_client.save()
            last_dump_at = time.time()
            last_dump_error = None
        except Exception as error:
            last_dump_error = str(error)
            logger.exception("Dump failed")


def prepare_storage() -> None:
    if not ADMIN_PASSWORD:
        raise RuntimeError("ADMIN_PASSWORD is required")
    ensure_state_dirs()
    BRANDING_DIR.mkdir(parents=True, exist_ok=True)
    wait_for_mysql()
    wait_for_redis()
    dump_path = dump_mysql_path()
    if should_restore(dump_path.is_file(), schema_ready()):
        logger.info("Restoring MySQL from %s", dump_path)
        restore_mysql(dump_path)
    apply_schema()
    if redis_client.get(ONAIR_KEY) is None:
        redis_client.set(ONAIR_KEY, json.dumps({"status": "idle"}, ensure_ascii=False))


async def dump_loop() -> None:
    while True:
        await asyncio.sleep(DUMP_INTERVAL_SEC)
        await asyncio.to_thread(write_dumps)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    await asyncio.to_thread(prepare_storage)
    task = None
    if DUMP_INTERVAL_SEC > 0:
        task = asyncio.create_task(dump_loop())
    playout.start()
    try:
        yield
    finally:
        playout.shutdown()
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await asyncio.to_thread(write_dumps)


app = FastAPI(title="TV App", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "HEAD"],
    allow_headers=["*"],
)
app.include_router(admin_router, dependencies=[Depends(authenticate_admin)])


@app.middleware("http")
async def count_live_traffic(request, call_next):
    response = await call_next(request)
    if request.method == "GET" and request.url.path.startswith("/live/"):
        length = response.headers.get("content-length")
        if length and length.isdigit():
            note_served(int(length))
    return response


@app.get("/health")
async def health():
    mysql_ok = True
    redis_ok = True
    try:
        with transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 AS ok")
                cursor.fetchone()
    except Exception:
        mysql_ok = False
    try:
        redis_ok = bool(redis_client.ping())
    except Exception:
        redis_ok = False
    status_name = "ok" if mysql_ok and redis_ok else "degraded"
    onair = {}
    try:
        raw_onair = redis_client.get(ONAIR_KEY)
        if raw_onair:
            onair = json.loads(raw_onair)
    except Exception:
        logger.exception("On-air read failed")
    return {
        "status": status_name,
        "uptime_sec": round(time.time() - started_at, 1),
        "mysql": "ok" if mysql_ok else "down",
        "redis": "ok" if redis_ok else "down",
        "catalog_mounted": CATALOG_DIR.is_dir(),
        "branding_mounted": BRANDING_DIR.is_dir(),
        "public_base_url": PUBLIC_BASE_URL,
        "playout": onair.get("status", "idle"),
        "hls": (HLS_DIR / "index.m3u8").is_file(),
        "playout_error": onair.get("error"),
        "port": PORT,
        "last_dump_at": last_dump_at,
        "last_dump_error": last_dump_error,
    }


@app.get("/api/guide")
async def guide():
    cached = None
    try:
        cached = redis_client.get(GUIDE_KEY)
    except Exception:
        logger.exception("Guide cache read failed")
    if cached:
        return JSONResponse(json.loads(cached))
    now = datetime.now(MOSCOW)
    with transaction() as connection:
        payload = load_guide(connection, now)
    try:
        redis_client.set(GUIDE_KEY, json.dumps(payload, ensure_ascii=False), ex=5)
    except Exception:
        logger.exception("Guide cache write failed")
    return payload


@app.get("/live/{filename}")
async def live_file(filename: str):
    if "/" in filename or "\\" in filename or filename.startswith("."):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    # Older app versions may request a previously available quality directly.
    if filename in ("stream_1.m3u8", "stream_2.m3u8"):
        filename = "stream_0.m3u8"
    path = HLS_DIR / filename
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Эфир ещё не запущен",
        )
    media_type = "application/vnd.apple.mpegurl" if filename.endswith(".m3u8") else "video/MP2T"
    return FileResponse(path, media_type=media_type)


@app.get("/admin")
async def admin_page(_user: str = Depends(authenticate_admin)):
    return FileResponse(
        ADMIN_HTML,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/admin/channel-logo.png")
async def admin_channel_logo(_user: str = Depends(authenticate_admin)):
    return FileResponse(Path(__file__).with_name("channel-logo.png"), media_type="image/png")


@app.get("/admin/hls.min.js")
async def admin_hls_script(_user: str = Depends(authenticate_admin)):
    return FileResponse(Path(__file__).with_name("hls.min.js"), media_type="application/javascript")


@app.get("/api/admin/host")
async def admin_host(_user: str = Depends(authenticate_admin)):
    return snapshot()


@app.get("/api/admin/status")
async def admin_status(_user: str = Depends(authenticate_admin)):
    body = await health()
    with transaction() as connection:
        titles = list_titles(connection)
    onair_raw = redis_client.get(ONAIR_KEY)
    body["onair"] = json.loads(onair_raw) if onair_raw else {"status": "idle"}
    body["titles"] = titles
    body["dump_path"] = str(dump_mysql_path())
    return body


@app.post("/api/admin/catalog/scan")
async def admin_scan(_user: str = Depends(authenticate_admin)):
    try:
        with playout.edit_lock:
            with transaction() as connection:
                summary = scan_catalog(connection, CATALOG_DIR)
                titles = list_titles(connection)
    except FileNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    try:
        redis_client.delete(GUIDE_KEY)
    except Exception:
        logger.exception("Guide cache clear failed")
    return {"summary": summary, "titles": titles}
