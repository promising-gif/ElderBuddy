import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("ELDERBUDDY_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(os.getenv("ELDERBUDDY_DB_PATH", str(DATA_DIR / "elderbuddy.db")))
DEMO_USER_ID = os.getenv("ELDERBUDDY_USER_ID", "u_demo_001")
LOG_LEVEL = os.getenv("ELDERBUDDY_LOG_LEVEL", "INFO")
LOG_DIR = Path(os.getenv("ELDERBUDDY_LOG_DIR", str(BASE_DIR / "logs")))
