import logging
import re
import time
from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

from app.config import (
    MYSQL_DATABASE,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_ROOT_PASSWORD,
    MYSQL_USER,
    SCHEMA_PATH,
)

_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]+$")

logger = logging.getLogger("db")


def connect():
    return pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DATABASE,
        charset="utf8mb4",
        autocommit=False,
        cursorclass=DictCursor,
    )


@contextmanager
def transaction():
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _identifier(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise RuntimeError("MySQL user or database name may contain only letters, digits, underscores, and hyphens")
    return value


def align_mysql_user_password() -> None:
    """The official MySQL image applies MYSQL_PASSWORD only when the volume is empty."""
    if not MYSQL_ROOT_PASSWORD or not MYSQL_PASSWORD:
        return
    user = _identifier(MYSQL_USER)
    database = _identifier(MYSQL_DATABASE)
    connection = pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user="root",
        password=MYSQL_ROOT_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with connection.cursor() as cursor:
            try:
                cursor.execute(f"ALTER USER '{user}'@'%' IDENTIFIED BY %s", (MYSQL_PASSWORD,))
            except pymysql.err.OperationalError as error:
                if not error.args or error.args[0] != 1396:
                    raise
                cursor.execute(f"CREATE USER '{user}'@'%' IDENTIFIED BY %s", (MYSQL_PASSWORD,))
            cursor.execute(f"GRANT ALL PRIVILEGES ON `{database}`.* TO '{user}'@'%'")
    finally:
        connection.close()
    logger.info("MySQL password for %s set from the environment", user)


def wait_for_mysql(attempts: int = 60, pause_sec: float = 1.0) -> None:
    last_error = None
    aligned = False
    for _ in range(attempts):
        try:
            connection = connect()
            connection.close()
            return
        except pymysql.err.OperationalError as error:
            last_error = error
            if not aligned and error.args and error.args[0] == 1045:
                aligned = True
                try:
                    align_mysql_user_password()
                except Exception:
                    logger.exception("Could not update the MySQL user password")
                continue
            time.sleep(pause_sec)
        except Exception as error:
            last_error = error
            time.sleep(pause_sec)
    raise RuntimeError(f"MySQL is not reachable at {MYSQL_HOST}:{MYSQL_PORT}") from last_error


def schema_ready() -> bool:
    with transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS found
                FROM information_schema.tables
                WHERE table_schema = %s AND table_name = 'titles'
                """,
                (MYSQL_DATABASE,),
            )
            row = cursor.fetchone()
    return bool(row and row["found"])


def apply_schema() -> None:
    script = SCHEMA_PATH.read_text(encoding="utf-8")
    statements = [part.strip() for part in script.split(";") if part.strip()]
    with transaction() as connection:
        with connection.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
    logger.info("Schema applied from %s", SCHEMA_PATH)
