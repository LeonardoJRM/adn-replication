"""Logging estructurado (JSON) con rotación y buffer en memoria para la GUI."""
from __future__ import annotations

import collections
import json
import logging
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Deque, Dict, List

from worker.config import Settings

_MEMORY_LOGS: Deque[str] = collections.deque(maxlen=1200)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class MemoryBufferHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            _MEMORY_LOGS.append(self.format(record))
        except Exception:
            pass


def get_recent_logs(limit: int = 250) -> List[str]:
    if limit <= 0:
        return []
    items = list(_MEMORY_LOGS)
    return items[-limit:]


def clear_memory_logs() -> None:
    _MEMORY_LOGS.clear()


def read_service_log_tail(log_dir: Path, filename: str = "adn_service.log", limit: int = 250) -> List[str]:
    """Lee las últimas líneas del log rotativo del servicio de Windows (JSON o texto)."""
    path = Path(log_dir) / filename
    if not path.exists():
        return []
    try:
        raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []

    formatted: List[str] = []
    for line in raw_lines[-limit:]:
        try:
            obj = json.loads(line)
            ts = str(obj.get("ts", ""))[11:19]
            lvl = str(obj.get("level", "INFO"))
            msg = str(obj.get("msg", ""))
            sql_txt = obj.get("sql")
            formatted.append(f"{ts} [{lvl}] {msg}")
            if sql_txt:
                formatted.append(f"         SQL> {sql_txt}")
        except Exception:
            formatted.append(line)
    return formatted


def setup_logging(settings: Settings, log_filename: str = "adn_replication.log") -> logging.Logger:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("adn_replication")
    logger.setLevel(getattr(logging, settings.log_level, logging.INFO))
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter: logging.Formatter
    if settings.log_format == "json":
        formatter = JsonFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
        )

    log_path: Path = settings.log_dir / log_filename
    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s")
    )

    mem_handler = MemoryBufferHandler()
    mem_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
    )

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    logger.addHandler(mem_handler)
    return logger
