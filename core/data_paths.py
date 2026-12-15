import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("GAVATCORE_DATA_DIR", str(PROJECT_ROOT / "data"))).expanduser()
TENANT_DB_PATH = os.getenv("GAVATCORE_DB_PATH", "gavatcore_v2.db")
_tenant_db_path = Path(TENANT_DB_PATH).expanduser()
BOT_DB_PATH = (
    _tenant_db_path if _tenant_db_path.is_absolute() else PROJECT_ROOT / _tenant_db_path
)
CAMPAIGN_DB_PATH = Path(
    os.getenv("GAVATCORE_CAMPAIGN_DB", str(DATA_DIR / "baron_campaign.sqlite3"))
).expanduser()
