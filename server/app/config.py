import os
from pathlib import Path

PORT = int(os.environ.get("PORT", "8073"))
PUBLIC_BASE_URL = os.environ.get(
    "PUBLIC_BASE_URL", "http://localhost:8073"
).rstrip("/")
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

MYSQL_HOST = os.environ.get("MYSQL_HOST", "mysql")
MYSQL_PORT = int(os.environ.get("MYSQL_PORT", "3306"))
MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "tv-app")
MYSQL_USER = os.environ.get("MYSQL_USER", "tv-app")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
MYSQL_ROOT_PASSWORD = os.environ.get("MYSQL_ROOT_PASSWORD", "")

REDIS_HOST = os.environ.get("REDIS_HOST", "redis")
REDIS_PORT = int(os.environ.get("REDIS_PORT", "6379"))

STATE_DIR = Path(os.environ.get("STATE_DIR", "/opt/tv-app"))
CATALOG_DIR = Path(os.environ.get("CATALOG_DIR", "/catalog"))
BRANDING_DIR = Path(os.environ.get("BRANDING_DIR", str(STATE_DIR / "branding")))
HLS_DIR = STATE_DIR / "hls"
DUMP_INTERVAL_SEC = int(os.environ.get("DUMP_INTERVAL_SEC", "300"))

SCHEMA_PATH = Path(os.environ.get("SCHEMA_PATH", "/app/schema.sql"))
if not SCHEMA_PATH.is_file():
    SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schema.sql"

AI_API_URL = os.environ.get("AI_API_URL", "")
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_MODEL = os.environ.get("AI_MODEL", "")
