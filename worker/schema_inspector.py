"""
Inspección dinámica de columnas desde information_schema.COLUMNS
con caché y exclusión automática de columnas AUTO_INCREMENT.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

import pymysql

from worker.metadata import TABLE_SPECS_BY_NAME


@dataclass(frozen=True)
class ColumnMeta:
    name: str
    data_type: str
    column_type: str
    is_nullable: bool
    extra: str

    @property
    def is_auto_increment(self) -> bool:
        return "auto_increment" in self.extra.lower()


class SchemaInspector:
    def __init__(self) -> None:
        self._cache: Dict[Tuple[str, str], List[ColumnMeta]] = {}

    def clear_cache(self) -> None:
        self._cache.clear()

    def get_columns(
        self, conn: pymysql.Connection, schema: str, table: str, refresh: bool = False
    ) -> List[ColumnMeta]:
        key = (schema.lower(), table.lower())
        if not refresh and key in self._cache:
            return self._cache[key]

        sql = """
            SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, EXTRA
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
        """
        with conn.cursor() as cur:
            cur.execute(sql, (schema, table))
            rows = cur.fetchall()

        cols = [
            ColumnMeta(
                name=r["COLUMN_NAME"],
                data_type=r["DATA_TYPE"],
                column_type=r["COLUMN_TYPE"],
                is_nullable=(r["IS_NULLABLE"] == "YES"),
                extra=r["EXTRA"] or "",
            )
            for r in rows
        ]
        self._cache[key] = cols
        return cols

    def get_replicable_columns(
        self,
        conn: pymysql.Connection,
        source_schema: str,
        dest_schema: str,
        table: str,
    ) -> List[str]:
        """
        Retorna la intersección ordenada de columnas entre origen y destino,
        excluyendo AUTO_INCREMENT configurados (ej. PDT_ID en adn_productos)
        para evitar colisiones de IDs entre sucursales.
        """
        src_cols = self.get_columns(conn, source_schema, table)
        dst_cols = self.get_columns(conn, dest_schema, table)
        dst_map = {c.name.lower(): c for c in dst_cols}

        spec = TABLE_SPECS_BY_NAME.get(table.lower())
        excluded = {c.lower() for c in spec.auto_increment_columns} if spec else set()
        has_nat = spec.has_natural_key if spec else True

        replicable: List[str] = []
        for col in src_cols:
            low = col.name.lower()
            if low in excluded or col.is_auto_increment:
                if spec is not None and has_nat:
                    continue
            if low in dst_map:
                replicable.append(col.name)
        return replicable

    def compare_schemas(
        self, conn: pymysql.Connection, source_schema: str, dest_schema: str, table: str
    ) -> Dict[str, List[str]]:
        src = {c.name.lower(): c.name for c in self.get_columns(conn, source_schema, table)}
        dst = {c.name.lower(): c.name for c in self.get_columns(conn, dest_schema, table)}
        return {
            "missing_in_dest": [src[k] for k in sorted(src.keys() - dst.keys())],
            "extra_in_dest": [dst[k] for k in sorted(dst.keys() - src.keys())],
        }
