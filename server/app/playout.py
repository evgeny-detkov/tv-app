import json
import logging
import os
import signal
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path

import redis

from app.clock import MOSCOW, as_wall
from app.config import BRANDING_DIR, HLS_DIR, REDIS_HOST, REDIS_PORT, STATE_DIR
from app.db import transaction
from app.plan_store import active_episode_path, branding_file, extend_auto

logger = logging.getLogger("playout")
ONAIR_KEY = "onair"
GUIDE_KEY = "guide:public"
LATE_SEC = 15
LOG_MAX_BYTES = 10 * 1024 * 1024
LOG_RETAIN_BYTES = 1024 * 1024

redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)


def _set_onair(payload: dict) -> None:
    try:
        redis_client.set(ONAIR_KEY, json.dumps(payload, ensure_ascii=False))
        redis_client.delete(GUIDE_KEY)
    except Exception:
        logger.exception("Redis on-air update failed")


def _clear_hls() -> None:
    HLS_DIR.mkdir(parents=True, exist_ok=True)
    for path in HLS_DIR.iterdir():
        if path.is_file():
            path.unlink()


def _has_audio(path: Path) -> bool:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    return bool(result.stdout.strip())


def _logo_path() -> Path | None:
    custom = BRANDING_DIR / "logo.png"
    if custom.is_file():
        return custom
    bundled = Path(__file__).resolve().parent / "channel-logo.png"
    if bundled.is_file():
        return bundled
    return None


FIT = (
    "scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2,"
    "pad=960:540:(ow-iw)/2:(oh-ih)/2:black,fps=25,format=yuv420p,setsar=1"
)
def _hls_args(start_number: int, audio_map: str, shortest: bool = False) -> list[str]:
    args = [
        "-map", "[vout]",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "animation",
        "-pix_fmt", "yuv420p",
        "-g", "50", "-keyint_min", "50",
        "-b:v", "1200k", "-maxrate", "1300k", "-bufsize", "2400k",
        "-map", audio_map,
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-max_muxing_queue_size", "1024",
    ]
    if shortest:
        args.append("-shortest")
    args.extend([
        "-f",
        "hls",
        "-hls_time",
        "2",
        "-hls_list_size",
        "8",
        "-hls_flags",
        "delete_segments+append_list+omit_endlist+independent_segments+program_date_time+temp_file",
        "-var_stream_map",
        "v:0,a:0",
        "-master_pl_name",
        "index.m3u8",
        "-start_number",
        str(start_number),
        "-hls_segment_filename",
        str(HLS_DIR / "seg_%v_%05d.ts"),
        str(HLS_DIR / "stream_%v.m3u8"),
    ])
    return args


def _with_logo(command: list[str], video_index: str, logo_index: int) -> list[str]:
    logo = _logo_path()
    if logo is None:
        filters = f"[{video_index}]{FIT}[vout]"
        return command + ["-filter_complex", filters]
    filters = (
        f"[{video_index}]{FIT}[base];"
        f"[{logo_index}:v]scale=-2:72:flags=lanczos,format=rgba[lg];"
        f"[base][lg]overlay=W-w-24:24:format=auto[vout]"
    )
    return command + [
        "-loop",
        "1",
        "-framerate",
        "25",
        "-i",
        str(logo),
        "-filter_complex",
        filters,
    ]


def _media_command(path: Path, start_number: int) -> list[str]:
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning", "-re", "-i", str(path)]
    if _has_audio(path):
        cmd = _with_logo(command, "0:v:0", 1)
        audio_map = "0:a:0"
    else:
        command += ["-re", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        cmd = _with_logo(command, "0:v:0", 2)
        audio_map = "1:a"
    return cmd + _hls_args(start_number, audio_map, shortest=True)


def _slate_command(start_number: int) -> list[str]:
    command = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-re",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=960x540:r=25",
        "-re",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo",
    ]
    cmd = _with_logo(command, "0:v", 2)
    return cmd + _hls_args(start_number, "1:a", shortest=False)


def _kill(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except OSError:
        process.terminate()


def _trim_log(path: Path) -> None:
    try:
        with path.open("r+b") as log:
            log.seek(0, os.SEEK_END)
            if log.tell() <= LOG_MAX_BYTES:
                return
            log.seek(-LOG_RETAIN_BYTES, os.SEEK_END)
            tail = log.read()
            log.seek(0)
            log.write(tail)
            log.truncate()
    except OSError:
        logger.exception("Failed to trim FFmpeg log")


class Playout:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.edit_lock = threading.RLock()
        self.current_slot: dict | None = None
        self._encoder: subprocess.Popen | None = None
        self._segment = 0

    def start(self) -> None:
        with self._lock:
            self._stop.set()
            self._kill_children()
            if self._thread is not None:
                self._thread.join(timeout=8)
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, name="playout", daemon=True)
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._kill_children()
        if self._thread is not None:
            self._thread.join(timeout=8)

    def _kill_children(self) -> None:
        _kill(self._encoder)

    def _segment_start(self) -> int:
        highest = self._segment
        if HLS_DIR.is_dir():
            for path in HLS_DIR.glob("seg_*.ts"):
                parts = path.stem.split("_")
                if parts[-1].isdigit():
                    highest = max(highest, int(parts[-1]))
        self._segment = highest + 1
        return self._segment

    def _remember_segments(self) -> None:
        if not HLS_DIR.is_dir():
            return
        for path in HLS_DIR.glob("seg_*.ts"):
            parts = path.stem.split("_")
            if parts[-1].isdigit():
                self._segment = max(self._segment, int(parts[-1]))

    def _log_tail(self) -> str:
        path = STATE_DIR / "logs" / "ffmpeg.log"
        try:
            with path.open("rb") as log:
                log.seek(0, os.SEEK_END)
                log.seek(max(0, log.tell() - 600))
                return log.read().decode("utf-8", errors="replace").strip()
        except OSError:
            return ""

    def _run(self) -> None:
        log_path = STATE_DIR / "logs" / "ffmpeg.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists():
            _trim_log(log_path)
        log_handle = open(log_path, "ab", buffering=0)
        _clear_hls()
        try:
            while not self._stop.is_set():
                try:
                    with self.edit_lock:
                        slot = self._take_slot()
                        if slot is not None:
                            self._begin_slot(slot)
                            self.current_slot = slot
                except Exception:
                    logger.exception("Playout query failed")
                    self._stop.wait(2)
                    continue
                if slot is None:
                    _set_onair({"status": "standby"})
                    code = self._broadcast(_slate_command(self._segment_start()), log_handle, self._program_waiting)
                else:
                    media = _slot_path(slot)
                    code = self._broadcast(
                        _media_command(media, self._segment_start()),
                        log_handle,
                        lambda: False,
                    )
                    if self._stop.is_set():
                        break
                    try:
                        with self.edit_lock:
                            try:
                                with transaction() as connection:
                                    if code == 0:
                                        _finish_slot(connection, slot)
                                    else:
                                        logger.error("ffmpeg failed for slot %s: %s", slot["id"], self._log_tail())
                                        _set_onair({"status": "error", "error": self._log_tail()})
                                        _drop_slot(connection, slot)
                            finally:
                                self.current_slot = None
                    except Exception:
                        logger.exception("Failed to advance slot %s", slot["id"])
                if self._stop.is_set():
                    break
                if code not in (0, None):
                    self._stop.wait(2)
        finally:
            with self.edit_lock:
                self.current_slot = None
            self._kill_children()
            log_handle.close()
            _set_onair({"status": "idle"})

    def _broadcast(self, command: list[str], log_handle, stop_when) -> int | None:
        logger.info("Starting ffmpeg")
        self._encoder = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=log_handle,
            start_new_session=True,
        )
        while not self._stop.is_set():
            _trim_log(STATE_DIR / "logs" / "ffmpeg.log")
            if self._encoder.poll() is not None:
                self._remember_segments()
                return self._encoder.returncode
            try:
                finished = stop_when()
            except Exception:
                logger.exception("Playout query failed")
                finished = False
            if finished:
                break
            self._stop.wait(0.4)
        _kill(self._encoder)
        if self._encoder is not None:
            try:
                self._encoder.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self._encoder.pid, signal.SIGKILL)
                except OSError:
                    self._encoder.kill()
        self._remember_segments()
        return 0

    def _program_waiting(self) -> bool:
        now = datetime.now(MOSCOW)
        with self.edit_lock:
            with transaction() as connection:
                extend_auto(connection, now)
                slot = _next_slot(connection, now)
        if slot is None:
            return False
        return _aware(slot["starts_at"]) <= now + timedelta(seconds=0.2)

    def _take_slot(self) -> dict | None:
        now = datetime.now(MOSCOW)
        with transaction() as connection:
            extend_auto(connection, now)
            slot = _next_slot(connection, now)
            if slot is None:
                return None
            if _late(slot, now):
                _restart_slot(connection, slot, now)
                slot = _next_slot(connection, now)
            if slot is None:
                return None
            if _aware(slot["starts_at"]) > now + timedelta(seconds=0.2):
                return None
            media = _slot_path(slot)
            if media is None or not media.is_file():
                _drop_slot(connection, slot)
                return None
        return slot

    def _begin_slot(self, slot: dict) -> None:
        started = datetime.now(MOSCOW)
        if slot["kind"] == "episode" and slot["episode_id"] is not None:
            with transaction() as connection:
                _mark_premiere(connection, slot["episode_id"], started)
        _set_onair(
            {
                "status": "playing",
                "slot_id": slot["id"],
                "kind": slot["kind"],
                "title": slot.get("title_name") or "",
                "episode": slot.get("episode_number"),
                "started_at": started.isoformat(),
            }
        )


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=MOSCOW)
    return value.astimezone(MOSCOW)


def _late(slot: dict, now: datetime) -> bool:
    start = _aware(slot["starts_at"])
    return (now - start).total_seconds() > LATE_SEC


def _slot_path(slot: dict) -> Path | None:
    if slot["branding_file"]:
        return branding_file(slot["branding_file"])
    if slot["relative_path"]:
        return active_episode_path(slot["relative_path"])
    return None


def _next_slot(connection, now: datetime):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                slots.id,
                slots.starts_at,
                slots.ends_at,
                slots.kind,
                slots.episode_id,
                slots.branding_file,
                slots.publication_id,
                episodes.relative_path,
                episodes.episode_number,
                COALESCE(titles.display_name, titles.folder_name) AS title_name
            FROM channel_state state
            JOIN plan_slots slots ON slots.publication_id = state.active_publication_id
            LEFT JOIN episodes ON episodes.id = slots.episode_id
            LEFT JOIN seasons ON seasons.id = episodes.season_id
            LEFT JOIN titles ON titles.id = seasons.title_id
            WHERE state.id = 1 AND slots.ends_at > %s
            ORDER BY slots.starts_at
            LIMIT 1
            """,
            (as_wall(now),),
        )
        return cursor.fetchone()


def _shift_after(connection, publication_id: int, after: datetime, delta: timedelta) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, starts_at, ends_at
            FROM plan_slots
            WHERE publication_id = %s AND starts_at >= %s
            ORDER BY starts_at
            """,
            (publication_id, after),
        )
        rows = cursor.fetchall()
        for row in rows:
            cursor.execute(
                "UPDATE plan_slots SET starts_at = %s, ends_at = %s WHERE id = %s",
                (row["starts_at"] + delta, row["ends_at"] + delta, row["id"]),
            )


def _finish_slot(connection, slot: dict) -> None:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM plan_slots WHERE id = %s", (slot["id"],))


def _drop_slot(connection, slot: dict) -> None:
    delta = slot["starts_at"] - slot["ends_at"]
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM plan_slots WHERE id = %s", (slot["id"],))
    _shift_after(connection, slot["publication_id"], slot["ends_at"], delta)


def _restart_slot(connection, slot: dict, now: datetime) -> None:
    duration = slot["ends_at"] - slot["starts_at"]
    new_start = as_wall(now)
    new_end = new_start + duration
    delta = new_end - slot["ends_at"]
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE plan_slots SET starts_at = %s, ends_at = %s WHERE id = %s",
            (new_start, new_end, slot["id"]),
        )
    _shift_after(connection, slot["publication_id"], slot["ends_at"], delta)
    if slot["kind"] == "episode" and slot["episode_id"] is not None:
        _mark_premiere(connection, slot["episode_id"], now)


def _mark_premiere(connection, episode_id: int, started: datetime) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO premieres (episode_id, started_at)
            VALUES (%s, %s) AS new
            ON DUPLICATE KEY UPDATE started_at = new.started_at
            """,
            (episode_id, as_wall(started)),
        )


playout = Playout()
