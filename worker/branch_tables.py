"""
Repositorio de configuración dinámica de tablas a replicar por sucursal
(`adn_sucursal_tablas_sync`).

Permite que cada sucursal (ADN001, ADN002, ...) defina exactamente qué
tablas maestras y qué tablas heredadas (FK) desea recibir desde el maestro,
eliminando el acoplamiento a una lista fija de 12 tablas.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set

import pymysql

from worker.fk_resolver import get_primary_or_unique_key
from worker.metadata import MASTER_TABLES, TABLE_SPECS_BY_NAME, TableSpec


@dataclass
class BranchTableConfig:
    suc_codigo: str
    tabla: str
    activa: bool
    es_herencia_fk: bool
    requerida_por: str
    intervalo_sec: int
    orden_topologico: int


def resolve_dynamic_table_spec(
    conn: pymysql.Connection, source_schema: str, table_name: str
) -> TableSpec:
    """
    Usa el TableSpec curado si existe en MASTER_TABLES; de lo contrario,
    construye uno dinámicamente desde information_schema.STATISTICS.
    """
    existing = TABLE_SPECS_BY_NAME.get(table_name.lower())
    if existing is not None:
        return existing

    pk_cols = get_primary_or_unique_key(conn, source_schema, table_name)
    if not pk_cols:
        raise ValueError(
            f"La tabla '{table_name}' no tiene PRIMARY KEY ni índice UNIQUE en '{source_schema}'."
        )
    return TableSpec(
        name=table_name,
        order=500,
        pk_columns=pk_cols,
        notes="Tabla configurada dinámicamente por sucursal",
    )


def get_branch_tables(
    conn: pymysql.Connection, suc_codigo: str, only_active: bool = True
) -> List[BranchTableConfig]:
    sql = """
        SELECT SUC_CODIGO, TABLA, ACTIVA, ES_HERENCIA_FK, REQUERIDA_POR, INTERVALO_SEC, ORDEN_TOPOLOGICO
        FROM adn_sucursal_tablas_sync
        WHERE SUC_CODIGO = %s
    """
    if only_active:
        sql += " AND ACTIVA = 1"
    sql += " ORDER BY ES_HERENCIA_FK DESC, ORDEN_TOPOLOGICO ASC, TABLA ASC"

    with conn.cursor() as cur:
        cur.execute(sql, (suc_codigo,))
        rows = cur.fetchall()

    return [
        BranchTableConfig(
            suc_codigo=str(r["SUC_CODIGO"]),
            tabla=str(r["TABLA"]),
            activa=bool(r["ACTIVA"]),
            es_herencia_fk=bool(r["ES_HERENCIA_FK"]),
            requerida_por=str(r.get("REQUERIDA_POR") or ""),
            intervalo_sec=int(r.get("INTERVALO_SEC") or 5),
            orden_topologico=int(r.get("ORDEN_TOPOLOGICO") or 100),
        )
        for r in rows
    ]


def get_branch_table_summary(conn: pymysql.Connection) -> Dict[str, str]:
    """Retorna resumen legible por sucursal, ej. {'ADN001': '12 + 4 FK'}."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              SUC_CODIGO,
              SUM(CASE WHEN ACTIVA = 1 AND ES_HERENCIA_FK = 0 THEN 1 ELSE 0 END) AS base_cnt,
              SUM(CASE WHEN ACTIVA = 1 AND ES_HERENCIA_FK = 1 THEN 1 ELSE 0 END) AS fk_cnt
            FROM adn_sucursal_tablas_sync
            GROUP BY SUC_CODIGO
            """
        )
        rows = cur.fetchall()

    result: Dict[str, str] = {}
    for r in rows:
        base_cnt = int(r.get("base_cnt") or 0)
        fk_cnt = int(r.get("fk_cnt") or 0)
        if base_cnt == 0 and fk_cnt == 0:
            result[str(r["SUC_CODIGO"]).upper()] = "sin configurar"
        elif fk_cnt > 0:
            result[str(r["SUC_CODIGO"]).upper()] = f"{base_cnt} + {fk_cnt} FK"
        else:
            result[str(r["SUC_CODIGO"]).upper()] = f"{base_cnt} tablas"
    return result


def get_active_tables_for_branch(
    conn: pymysql.Connection, suc_codigo: str, fallback_to_masters: bool = True
) -> Set[str]:
    """Retorna conjunto en minúsculas de tablas activas configuradas para una sucursal."""
    rows = get_branch_tables(conn, suc_codigo, only_active=True)
    if rows:
        return {r.tabla.lower() for r in rows}
    if fallback_to_masters:
        return {t.name.lower() for t in MASTER_TABLES}
    return set()


def get_all_active_monitored_tables(conn: pymysql.Connection) -> Dict[str, int]:
    """
    Devuelve la unión de todas las tablas activas configuradas en las sucursales
    activas, junto con el menor intervalo configurado para cada una:
      {tabla: intervalo_sec}
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.TABLA, MIN(t.INTERVALO_SEC) AS min_int
            FROM adn_sucursal_tablas_sync t
            INNER JOIN adn_sucursales_sync s ON s.SUC_CODIGO = t.SUC_CODIGO
            WHERE s.ACTIVO = 1 AND s.PAUSADO_MANUAL = 0 AND t.ACTIVA = 1
            GROUP BY t.TABLA
            ORDER BY MIN(t.ORDEN_TOPOLOGICO) ASC, t.TABLA ASC
            """
        )
        rows = cur.fetchall()
    return {str(r["TABLA"]): max(1, int(r["min_int"] or 5)) for r in rows}


def save_branch_tables(
    conn: pymysql.Connection,
    suc_codigo: str,
    selected_tables: Sequence[str],
    fk_details: Optional[Sequence[Dict[str, Any]]] = None,
    selected_fk_parents: Optional[Sequence[str]] = None,
) -> int:
    """
    Guarda de forma atómica la configuración de tablas (y herencia FK elegida)
    para una sucursal en `adn_sucursal_tablas_sync`.
    """
    fk_map: Dict[str, str] = {}
    for item in (fk_details or []):
        fk_map[str(item["table"]).lower()] = ", ".join(item.get("referenced_by") or [])

    sel_set = {t.lower() for t in selected_tables}
    fk_set = {t.lower() for t in (selected_fk_parents or []) if t.lower() not in sel_set}

    # Preservar intervalos existentes si ya estaban configurados
    existing_rows = get_branch_tables(conn, suc_codigo, only_active=False)
    prev_intervals = {r.tabla.lower(): r.intervalo_sec for r in existing_rows}

    records = []
    # Tablas elegidas directamente
    for tbl in selected_tables:
        spec = TABLE_SPECS_BY_NAME.get(tbl.lower())
        orden = spec.order if spec else 500
        intervalo = prev_intervals.get(
            tbl.lower(), spec.default_interval_sec if spec else 10
        )
        records.append((suc_codigo, tbl, 1, 0, None, intervalo, orden))

    # Tablas padre FK aprobadas por el usuario
    for tbl in (selected_fk_parents or []):
        if tbl.lower() not in fk_set:
            continue
        spec = TABLE_SPECS_BY_NAME.get(tbl.lower())
        orden = spec.order if spec else 50
        intervalo = prev_intervals.get(tbl.lower(), 30)
        req_by = fk_map.get(tbl.lower(), "")[:250]
        records.append((suc_codigo, tbl, 1, 1, req_by or None, intervalo, orden))

    with conn.cursor() as cur:
        cur.execute("DELETE FROM adn_sucursal_tablas_sync WHERE SUC_CODIGO = %s", (suc_codigo,))
        if records:
            cur.executemany(
                """
                INSERT INTO adn_sucursal_tablas_sync
                  (SUC_CODIGO, TABLA, ACTIVA, ES_HERENCIA_FK, REQUERIDA_POR, INTERVALO_SEC, ORDEN_TOPOLOGICO)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                records,
            )
    conn.commit()
    return len(records)


def seed_default_branch_tables(conn: pymysql.Connection, suc_codigo: str) -> int:
    """Inicializa una sucursal nueva con las 12 tablas maestras clásicas si no tiene filas."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS c FROM adn_sucursal_tablas_sync WHERE SUC_CODIGO = %s",
            (suc_codigo,),
        )
        if int(cur.fetchone()["c"]) > 0:
            return 0
        payload = [
            (suc_codigo, t.name, 1, 0, None, t.default_interval_sec, t.order)
            for t in MASTER_TABLES
        ]
        cur.executemany(
            """
            INSERT IGNORE INTO adn_sucursal_tablas_sync
              (SUC_CODIGO, TABLA, ACTIVA, ES_HERENCIA_FK, REQUERIDA_POR, INTERVALO_SEC, ORDEN_TOPOLOGICO)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            payload,
        )
    conn.commit()
    return len(payload)
