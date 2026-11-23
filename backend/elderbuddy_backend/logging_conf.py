import contextvars
import logging
from logging.handlers import RotatingFileHandler

from .config import LOG_DIR, LOG_LEVEL

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="-"
)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [request_id=%(request_id)s] %(name)s: %(message)s"
    )
    rid_filter = RequestIdFilter()

    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    stream.addFilter(rid_filter)
    root.addHandler(stream)

    file_handler = RotatingFileHandler(
        LOG_DIR / "backend.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(rid_filter)
    root.addHandler(file_handler)

    logger = logging.getLogger("elderbuddy")
    logger.setLevel(LOG_LEVEL)
    return logger


logger = logging.getLogger("elderbuddy")
