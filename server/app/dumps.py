import gzip
import logging
import os
import subprocess
import tempfile
from pathlib import Path

from app.config import (
    MYSQL_DATABASE,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
    STATE_DIR,
)

logger = logging.getLogger("dumps")


def dump_mysql_path() -> Path:
    return STATE_DIR / "dumps" / "mysql" / "latest.sql.gz"


def should_restore(dump_exists: bool, schema_ready: bool) -> bool:
    return dump_exists and not schema_ready


def ensure_state_dirs() -> None:
    (STATE_DIR / "dumps" / "mysql").mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "dumps" / "redis").mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "branding").mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "hls").mkdir(parents=True, exist_ok=True)
    (STATE_DIR / "logs").mkdir(parents=True, exist_ok=True)


def _client_defaults() -> str:
    handle, path = tempfile.mkstemp(prefix="tv-app-mysql-", suffix=".cnf")
    os.write(
        handle,
        (
            "[client]\n"
            f"host={MYSQL_HOST}\n"
            f"port={MYSQL_PORT}\n"
            f"user={MYSQL_USER}\n"
            f"password={MYSQL_PASSWORD}\n"
            "skip-ssl\n"
        ).encode(),
    )
    os.close(handle)
    os.chmod(path, 0o600)
    return path


def dump_mysql() -> Path:
    ensure_state_dirs()
    target = dump_mysql_path()
    temporary = target.with_name(target.name + ".partial")
    defaults = _client_defaults()
    try:
        process = subprocess.run(
            [
                "mysqldump",
                f"--defaults-extra-file={defaults}",
                "--single-transaction",
                "--no-tablespaces",
                "--default-character-set=utf8mb4",
                MYSQL_DATABASE,
            ],
            check=False,
            capture_output=True,
        )
        if process.returncode != 0:
            detail = process.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or f"mysqldump exited {process.returncode}")
    finally:
        os.unlink(defaults)
    temporary.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(temporary, "wb") as handle:
        handle.write(process.stdout)
    temporary.replace(target)
    logger.info("MySQL dump written to %s", target)
    return target


def restore_mysql(dump_path: Path | None = None) -> None:
    path = dump_path or dump_mysql_path()
    defaults = _client_defaults()
    sql = gzip.decompress(path.read_bytes())
    try:
        process = subprocess.run(
            [
                "mysql",
                f"--defaults-extra-file={defaults}",
                "--binary-mode",
                "--default-character-set=utf8mb4",
                MYSQL_DATABASE,
            ],
            input=sql,
            check=False,
            capture_output=True,
        )
        if process.returncode != 0:
            detail = process.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or f"mysql exited {process.returncode}")
    finally:
        os.unlink(defaults)
    logger.info("MySQL restored from %s", path)


def redis_dump_file() -> Path:
    return STATE_DIR / "dumps" / "redis" / "dump.rdb"
