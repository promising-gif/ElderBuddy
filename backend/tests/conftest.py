import os
import tempfile

_test_root = tempfile.mkdtemp(prefix="elderbuddy_test_")
os.environ.setdefault("ELDERBUDDY_DB_PATH", os.path.join(_test_root, "test.db"))
os.environ.setdefault("ELDERBUDDY_DATA_DIR", _test_root)
os.environ.setdefault("ELDERBUDDY_LOG_DIR", os.path.join(_test_root, "logs"))
