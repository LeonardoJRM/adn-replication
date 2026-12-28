"""Carga de configuración desde .env y variables de entorno (compatible con .exe)."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


def get_app_base_dir() -> Path:
    """Devuelve la carpeta base del repo o del ejecutable congelado (PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _parse_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "si", "on")


def _parse_csv(val: str | None) -> List[str]:
    if not val:
        return []
    return [item.strip() for item in val.split(",") if item.strip()]


@dataclass
class Settings:
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "adn_sync_user"
    db_password: str = ""
    db_source_schema: str = "adn"
    db_charset: str = "latin1"
    db_connect_timeout: int = 10
    db_read_timeout: int = 30
    db_write_timeout: int = 30

    worker_id: str = "adn-worker-01"
    poll_interval_sec: float = 1.0
    batch_size: int = 100
    max_retries: int = 10
    backoff_base_sec: float = 2.0
    backoff_max_sec: float = 300.0
    dry_run: bool = False
    allowed_branches: List[str] = None  # type: ignore[assignment]

    # Motor autónomo sin triggers (CHECKSUM TABLE + caché SQLite local)
    autonomous_mode: bool = True
    snapshot_db_path: Path = Path("data/adn_snapshots.sqlite")
    deep_audit_interval_sec: int = 900  # 15 minutos
    auto_heal_enabled: bool = True
    silent_baseline: bool = True
    sincro_external_enabled: bool = False

    log_dir: Path = Path("logs")
    log_level: str = "INFO"
    log_format: str = "json"
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 10

    service_name: str = "ADNReplicationService"
    service_display_name: str = "ADN Replication Sync Service"

    def __post_init__(self) -> None:
        if self.allowed_branches is None:
            self.allowed_branches = []

    @property
    def env_path(self) -> Path:
        return get_app_base_dir() / ".env"


def load_settings(env_file: str | Path | None = None) -> Settings:
    base = get_app_base_dir()
    candidate = Path(env_file) if env_file else base / ".env"
    if load_dotenv is not None and candidate.exists():
        load_dotenv(dotenv_path=candidate, override=False)

    log_dir_raw = os.getenv("LOG_DIR", "logs")
    log_dir = Path(log_dir_raw)
    if not log_dir.is_absolute():
        log_dir = base / log_dir

    snap_raw = os.getenv("SNAPSHOT_DB_PATH", "data/adn_snapshots.sqlite")
    snap_path = Path(snap_raw)
    if not snap_path.is_absolute():
        snap_path = base / snap_path

    return Settings(
        db_host=os.getenv("DB_HOST", "127.0.0.1"),
        db_port=int(os.getenv("DB_PORT", "3306")),
        db_user=os.getenv("DB_USER", "adn_sync_user"),
        db_password=os.getenv("DB_PASSWORD", ""),
        db_source_schema=os.getenv("DB_SOURCE_SCHEMA", "adn"),
        db_charset=os.getenv("DB_CHARSET", "latin1"),
        db_connect_timeout=int(os.getenv("DB_CONNECT_TIMEOUT", "10")),
        db_read_timeout=int(os.getenv("DB_READ_TIMEOUT", "30")),
        db_write_timeout=int(os.getenv("DB_WRITE_TIMEOUT", "30")),
        worker_id=os.getenv("WORKER_ID", "adn-worker-01"),
        poll_interval_sec=float(os.getenv("WORKER_POLL_INTERVAL_SEC", "1.0")),
        batch_size=int(os.getenv("WORKER_BATCH_SIZE", "100")),
        max_retries=int(os.getenv("WORKER_MAX_RETRIES", "10")),
        backoff_base_sec=float(os.getenv("WORKER_BACKOFF_BASE_SEC", "2.0")),
        backoff_max_sec=float(os.getenv("WORKER_BACKOFF_MAX_SEC", "300.0")),
        dry_run=_parse_bool(os.getenv("WORKER_DRY_RUN"), False),
        allowed_branches=[b.upper() for b in _parse_csv(os.getenv("WORKER_ALLOWED_BRANCHES"))],
        autonomous_mode=_parse_bool(os.getenv("AUTONOMOUS_MODE"), True),
        snapshot_db_path=snap_path,
        deep_audit_interval_sec=int(os.getenv("DEEP_AUDIT_INTERVAL_SEC", "900")),
        auto_heal_enabled=_parse_bool(os.getenv("AUTO_HEAL_ENABLED"), True),
        silent_baseline=_parse_bool(os.getenv("SILENT_BASELINE"), True),
        sincro_external_enabled=_parse_bool(os.getenv("SINCRO_EXTERNAL_ENABLED"), False),
        log_dir=log_dir,
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        log_format=os.getenv("LOG_FORMAT", "json").lower(),
        log_max_bytes=int(os.getenv("LOG_MAX_BYTES", str(10 * 1024 * 1024))),
        log_backup_count=int(os.getenv("LOG_BACKUP_COUNT", "10")),
        service_name=os.getenv("WINDOWS_SERVICE_NAME", "ADNReplicationService"),
        service_display_name=os.getenv(
            "WINDOWS_SERVICE_DISPLAY_NAME", "ADN Replication Sync Service"
        ),
    )


def _format_env_value(value: str) -> str:
    """Escapa valores con espacios o caracteres especiales para .env."""
    if any(ch in value for ch in (" ", "#", '"', "'", "\t")):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def settings_to_env_dict(settings: Settings) -> dict[str, str]:
    base = get_app_base_dir()
    try:
        log_dir_str = str(settings.log_dir.relative_to(base))
    except ValueError:
        log_dir_str = str(settings.log_dir)
    try:
        snap_str = str(settings.snapshot_db_path.relative_to(base))
    except ValueError:
        snap_str = str(settings.snapshot_db_path)

    return {
        "DB_HOST": settings.db_host,
        "DB_PORT": str(settings.db_port),
        "DB_USER": settings.db_user,
        "DB_PASSWORD": settings.db_password,
        "DB_SOURCE_SCHEMA": settings.db_source_schema,
        "DB_CHARSET": settings.db_charset,
        "DB_CONNECT_TIMEOUT": str(settings.db_connect_timeout),
        "DB_READ_TIMEOUT": str(settings.db_read_timeout),
        "DB_WRITE_TIMEOUT": str(settings.db_write_timeout),
        "WORKER_ID": settings.worker_id,
        "WORKER_POLL_INTERVAL_SEC": str(settings.poll_interval_sec),
        "WORKER_BATCH_SIZE": str(settings.batch_size),
        "WORKER_MAX_RETRIES": str(settings.max_retries),
        "WORKER_BACKOFF_BASE_SEC": str(settings.backoff_base_sec),
        "WORKER_BACKOFF_MAX_SEC": str(settings.backoff_max_sec),
        "WORKER_DRY_RUN": "true" if settings.dry_run else "false",
        "WORKER_ALLOWED_BRANCHES": ",".join(settings.allowed_branches),
        "AUTONOMOUS_MODE": "true" if settings.autonomous_mode else "false",
        "SNAPSHOT_DB_PATH": snap_str,
        "DEEP_AUDIT_INTERVAL_SEC": str(settings.deep_audit_interval_sec),
        "AUTO_HEAL_ENABLED": "true" if settings.auto_heal_enabled else "false",
        "SILENT_BASELINE": "true" if settings.silent_baseline else "false",
        "SINCRO_EXTERNAL_ENABLED": "true" if settings.sincro_external_enabled else "false",
        "LOG_DIR": log_dir_str,
        "LOG_LEVEL": settings.log_level,
        "LOG_FORMAT": settings.log_format,
        "LOG_MAX_BYTES": str(settings.log_max_bytes),
        "LOG_BACKUP_COUNT": str(settings.log_backup_count),
        "WINDOWS_SERVICE_NAME": settings.service_name,
        "WINDOWS_SERVICE_DISPLAY_NAME": settings.service_display_name,
    }


def save_settings(settings: Settings, env_file: str | Path | None = None) -> Path:
    """
    Persiste la configuración en .env y actualiza os.environ en caliente
    para que cualquier recarga en el proceso tome los valores inmediatamente.
    """
    target = Path(env_file) if env_file else settings.env_path
    target.parent.mkdir(parents=True, exist_ok=True)
    values = settings_to_env_dict(settings)

    sections = [
        ("Conexión MariaDB", [
            "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_SOURCE_SCHEMA",
            "DB_CHARSET", "DB_CONNECT_TIMEOUT", "DB_READ_TIMEOUT", "DB_WRITE_TIMEOUT",
        ]),
        ("Comportamiento del Worker", [
            "WORKER_ID", "WORKER_POLL_INTERVAL_SEC", "WORKER_BATCH_SIZE",
            "WORKER_MAX_RETRIES", "WORKER_BACKOFF_BASE_SEC", "WORKER_BACKOFF_MAX_SEC",
            "WORKER_DRY_RUN", "WORKER_ALLOWED_BRANCHES",
        ]),
        ("Motor Autónomo (Sin Triggers)", [
            "AUTONOMOUS_MODE", "SNAPSHOT_DB_PATH", "DEEP_AUDIT_INTERVAL_SEC",
            "AUTO_HEAL_ENABLED", "SILENT_BASELINE", "SINCRO_EXTERNAL_ENABLED",
        ]),
        ("Logging y Diagnóstico", [
            "LOG_DIR", "LOG_LEVEL", "LOG_FORMAT", "LOG_MAX_BYTES", "LOG_BACKUP_COUNT",
        ]),
        ("Servicio de Windows", [
            "WINDOWS_SERVICE_NAME", "WINDOWS_SERVICE_DISPLAY_NAME",
        ]),
    ]

    lines = [
        "# ============================================================",
        "# adn-replication - Configuración activa (.env)",
        "# Generado/actualizado desde ADN Replication Control Center",
        "# ============================================================",
        "",
    ]
    for title, keys in sections:
        lines.append(f"# --- {title} ---")
        for k in keys:
            lines.append(f"{k}={_format_env_value(values[k])}")
            os.environ[k] = values[k]
        lines.append("")

    target.write_text("\n".join(lines), encoding="utf-8")
    return target
