"""
Resolvedor dinámico de dependencias Foreign Key (FK) para MariaDB 10.3.

Evita el error `1452: Cannot add or update a child row: a foreign key constraint fails`
sin desactivar FOREIGN_KEY_CHECKS (preservando 100% integridad referencial):

  1. Descubre desde `information_schema.KEY_COLUMN_USAGE` todas las tablas padre
     auxiliares referenciadas por una tabla maestra (recursivamente: ej.
     adn_clientes -> adn_ciudades -> adn_estados).
  2. Obtiene la PK o índice único real desde `information_schema.STATISTICS`.
  3. Sincroniza en destino únicamente las filas padre faltantes (INSERT ... ON DUPLICATE KEY UPDATE
     o INSERT IGNORE) en orden topológico correcto (padres antes que hijos).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import pymysql

from worker.db import branch_bypass_session, quote_ident
from worker.schema_inspector import SchemaInspector

FKProgressCallback = Callable[[str], None]

CONTROL_TABLES_EXCLUDE = {
    "adn_sucursales_sync",
    "adn_sync_outbox",
    "adn_sync_estado_sucursal",
    "adn_sync_delete_audit",
    "adn_sync_config",
    "adn_sync_drift_log",
}


def list_schema_tables(conn: pymysql.Connection, schema: str) -> List[str]:
    """Lista todas las tablas base de usuario de un esquema (excluyendo control interno)."""
    sql = """
        SELECT TABLE_NAME
        FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = %s
          AND TABLE_TYPE = 'BASE TABLE'
        ORDER BY TABLE_NAME ASC
    """
    with conn.cursor() as cur:
        cur.execute(sql, (schema,))
        rows = cur.fetchall()
    return [
        str(r["TABLE_NAME"])
        for r in rows
        if str(r["TABLE_NAME"]).lower() not in CONTROL_TABLES_EXCLUDE
    ]


def discover_fk_dependencies_detail(
    conn: pymysql.Connection,
    source_schema: str,
    root_tables: Sequence[str],
) -> List[Dict[str, Any]]:
    """
    Devuelve la herencia FK de `root_tables` en orden topológico (ancestros primero),
    indicando para cada tabla padre heredada qué tablas seleccionadas dependen de ella.
    """
    root_set = {t.lower() for t in root_tables}
    ordered = discover_fk_parent_order(conn, source_schema, root_tables)

    # Mapear qué tabla(s) referencian directamente a cada tabla padre
    referenced_by: Dict[str, Set[str]] = {t.lower(): set() for t in ordered}
    all_to_inspect = list(root_tables) + list(ordered)
    seen_inspect: Set[str] = set()
    for tbl in all_to_inspect:
        low = tbl.lower()
        if low in seen_inspect:
            continue
        seen_inspect.add(low)
        for _local_col, ref_table, _ref_col in get_parent_fk_links(conn, source_schema, tbl):
            ref_low = ref_table.lower()
            if ref_low in referenced_by:
                referenced_by[ref_low].add(tbl)

    details: List[Dict[str, Any]] = []
    for parent in ordered:
        if parent.lower() in root_set:
            continue
        pk_cols = get_primary_or_unique_key(conn, source_schema, parent)
        deps = sorted(referenced_by.get(parent.lower(), set()))
        details.append(
            {
                "table": parent,
                "referenced_by": deps,
                "pk_columns": pk_cols,
            }
        )
    return details


def get_parent_fk_links(
    conn: pymysql.Connection, schema: str, table: str
) -> List[Tuple[str, str, str]]:
    """
    Retorna lista de (local_col, ref_table, ref_col) para las FKs de `schema.table`
    excluyendo auto-referencias.
    """
    sql = """
        SELECT COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
        FROM information_schema.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = %s
          AND TABLE_NAME = %s
          AND REFERENCED_TABLE_NAME IS NOT NULL
          AND REFERENCED_TABLE_NAME <> %s
    """
    with conn.cursor() as cur:
        cur.execute(sql, (schema, table, table))
        rows = cur.fetchall()
    return [
        (r["COLUMN_NAME"], r["REFERENCED_TABLE_NAME"], r["REFERENCED_COLUMN_NAME"])
        for r in rows
    ]


def get_primary_or_unique_key(
    conn: pymysql.Connection, schema: str, table: str
) -> List[str]:
    """Obtiene la PK real (o el primer índice UNIQUE) de cualquier tabla."""
    sql = """
        SELECT INDEX_NAME, SEQ_IN_INDEX, COLUMN_NAME
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = %s
          AND TABLE_NAME = %s
          AND NON_UNIQUE = 0
        ORDER BY (INDEX_NAME = 'PRIMARY') DESC, INDEX_NAME ASC, SEQ_IN_INDEX ASC
    """
    with conn.cursor() as cur:
        cur.execute(sql, (schema, table))
        rows = cur.fetchall()
    if not rows:
        return []
    first_idx = rows[0]["INDEX_NAME"]
    return [r["COLUMN_NAME"] for r in rows if r["INDEX_NAME"] == first_idx]


def discover_fk_parent_order(
    conn: pymysql.Connection,
    source_schema: str,
    root_tables: Sequence[str],
) -> List[str]:
    """
    Devuelve las tablas padre auxiliares en orden topológico (ancestros primero),
    excluyendo las propias `root_tables`.
    """
    root_set = {t.lower() for t in root_tables}
    visited: Set[str] = set()
    in_stack: Set[str] = set()
    ordered: List[str] = []

    def _dfs(table_name: str) -> None:
        key = table_name.lower()
        if key in visited or key in in_stack:
            return
        in_stack.add(key)
        for _local_col, ref_table, _ref_col in get_parent_fk_links(conn, source_schema, table_name):
            _dfs(ref_table)
        in_stack.discard(key)
        visited.add(key)
        if key not in root_set:
            ordered.append(table_name)

    for tbl in root_tables:
        _dfs(tbl)

    return ordered


def sync_auxiliary_parent_table(
    conn: pymysql.Connection,
    inspector: SchemaInspector,
    source_schema: str,
    dest_schema: str,
    table_name: str,
    batch_size: int = 500,
) -> int:
    """
    Copia registros faltantes de una tabla auxiliar padre desde `source_schema`
    hacia `dest_schema` usando INSERT IGNORE para no sobrescribir datos locales
    ni romper integridad referencial.
    """
    src_cols = inspector.get_columns(conn, source_schema, table_name)
    dst_cols = inspector.get_columns(conn, dest_schema, table_name)
    if not src_cols or not dst_cols:
        return 0

    dst_map = {c.name.lower() for c in dst_cols}
    common_cols = [c.name for c in src_cols if c.name.lower() in dst_map]
    if not common_cols:
        return 0

    col_sql = ", ".join(quote_ident(c) for c in common_cols)
    placeholders = ", ".join(["%s"] * len(common_cols))
    insert_sql = (
        f"INSERT IGNORE INTO {quote_ident(dest_schema)}.{quote_ident(table_name)} ({col_sql}) "
        f"VALUES ({placeholders})"
    )

    inserted_total = 0
    with branch_bypass_session(conn):
        with conn.cursor() as cur_read:
            cur_read.execute(
                f"SELECT {col_sql} FROM {quote_ident(source_schema)}.{quote_ident(table_name)}"
            )
            rows = cur_read.fetchall()

        if not rows:
            return 0

        for i in range(0, len(rows), batch_size):
            chunk = rows[i : i + batch_size]
            batch_vals = []
            for row in chunk:
                row_ci = {k.lower(): v for k, v in row.items()}
                batch_vals.append([row_ci.get(c.lower()) for c in common_cols])
            with conn.cursor() as cur_write:
                inserted_total += cur_write.executemany(insert_sql, batch_vals)
            conn.commit()

    return inserted_total


def sync_all_fk_parents(
    conn: pymysql.Connection,
    inspector: SchemaInspector,
    source_schema: str,
    dest_schema: str,
    target_tables: Sequence[str],
    only_parents: Optional[Sequence[str]] = None,
    progress_cb: Optional[FKProgressCallback] = None,
) -> Dict[str, int]:
    """
    Descubre y sincroniza las tablas padre auxiliares requeridas por `target_tables`
    antes de replicar/reconciliar. Si `only_parents` se especifica, únicamente
    sincroniza las tablas padre que el usuario haya seleccionado (respetando orden ancestral).
    """
    parents = discover_fk_parent_order(conn, source_schema, target_tables)
    if only_parents is not None:
        allowed = {p.lower() for p in only_parents}
        parents = [p for p in parents if p.lower() in allowed]
    results: Dict[str, int] = {}
    for idx, parent_tbl in enumerate(parents, start=1):
        if progress_cb:
            progress_cb(
                f"Sincronizando catálogo FK padre: {parent_tbl} ({idx}/{len(parents)})..."
            )
        try:
            count = sync_auxiliary_parent_table(
                conn, inspector, source_schema, dest_schema, parent_tbl
            )
            results[parent_tbl] = count
        except pymysql.MySQLError:
            conn.rollback()
            results[parent_tbl] = 0
    return results


def ensure_row_fk_parents(
    conn: pymysql.Connection,
    inspector: SchemaInspector,
    source_schema: str,
    dest_schema: str,
    table_name: str,
    row: Dict[str, Any],
    _seen: Optional[Set[Tuple[str, str]]] = None,
    logger: Optional[logging.Logger] = None,
) -> int:
    """
    Para el worker en tiempo real: cuando falla un INSERT/UPDATE por FK (1452),
    busca únicamente las filas padre exactas que necesita `row` y las inserta
    recursivamente en destino antes de reintentar.
    """
    if _seen is None:
        _seen = set()

    row_ci = {k.lower(): v for k, v in row.items()}
    inserted = 0

    for local_col, ref_table, ref_col in get_parent_fk_links(conn, source_schema, table_name):
        fk_val = row_ci.get(local_col.lower())
        if fk_val is None or fk_val == "":
            continue
        visit_key = (ref_table.lower(), f"{ref_col.lower()}={fk_val}")
        if visit_key in _seen:
            continue
        _seen.add(visit_key)

        with conn.cursor() as cur:
            cur.execute(
                f"SELECT * FROM {quote_ident(source_schema)}.{quote_ident(ref_table)} "
                f"WHERE {quote_ident(ref_col)} = %s LIMIT 1",
                (fk_val,),
            )
            parent_row = cur.fetchone()
        if parent_row is None:
            continue

        # Resolver ancestros recursivamente primero
        inserted += ensure_row_fk_parents(
            conn, inspector, source_schema, dest_schema, ref_table, parent_row,
            _seen=_seen, logger=logger,
        )

        src_cols = inspector.get_columns(conn, source_schema, ref_table)
        dst_cols = inspector.get_columns(conn, dest_schema, ref_table)
        dst_map = {c.name.lower() for c in dst_cols}
        common_cols = [c.name for c in src_cols if c.name.lower() in dst_map]
        if not common_cols:
            continue

        col_sql = ", ".join(quote_ident(c) for c in common_cols)
        placeholders = ", ".join(["%s"] * len(common_cols))
        p_ci = {k.lower(): v for k, v in parent_row.items()}
        vals = [p_ci.get(c.lower()) for c in common_cols]
        sql = (
            f"INSERT IGNORE INTO {quote_ident(dest_schema)}.{quote_ident(ref_table)} ({col_sql}) "
            f"VALUES ({placeholders})"
        )
        with branch_bypass_session(conn):
            with conn.cursor() as cur:
                affected = cur.execute(sql, vals)
                inserted += affected
                if affected > 0 and logger is not None:
                    try:
                        rendered = cur.mogrify(sql, vals)
                    except Exception:
                        rendered = sql
                    logger.info(
                        f"[AUTO-FK] Padre insertado {ref_table} ({ref_col}={fk_val}) -> {dest_schema}",
                        extra={
                            "extra_fields": {
                                "sql": rendered,
                                "tabla": ref_table,
                                "destino": dest_schema,
                                "filas": affected,
                            }
                        },
                    )
        conn.commit()

    return inserted
