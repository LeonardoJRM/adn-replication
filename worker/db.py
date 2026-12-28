"""Fábrica de conexiones PyMySQL ajustada para MariaDB 10.3 (latin1)."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import pymysql
from pymysql.cursors import DictCursor

from worker.config import Settings


def connect_mariadb(settings: Settings, schema: str | None = None, autocommit: bool = False) -> pymysql.Connection:
    return pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        database=schema or settings.db_source_schema,
        charset=settings.db_charset,
        cursorclass=DictCursor,
        autocommit=autocommit,
        connect_timeout=settings.db_connect_timeout,
        read_timeout=settings.db_read_timeout,
        write_timeout=settings.db_write_timeout,
    )


@contextmanager
def branch_bypass_session(conn: pymysql.Connection) -> Iterator[None]:
    """
    Habilita @ADN_SYNC_BYPASS = 1 solo durante la operación de replicación
    del worker sobre la sucursal destino, para atravesar los triggers guard
    que bloquean ediciones manuales.
    """
    with conn.cursor() as cur:
        cur.execute("SET @ADN_SYNC_BYPASS = 1")
    try:
        yield
    finally:
        try:
            with conn.cursor() as cur:
                cur.execute("SET @ADN_SYNC_BYPASS = 0")
        except Exception:
            pass


def quote_ident(identifier: str) -> str:
    """Escapa identificadores SQL de forma segura para MariaDB."""
    escaped = identifier.replace("`", "``")
    return f"`{escaped}`"
