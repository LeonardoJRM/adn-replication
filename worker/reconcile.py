"""
Herramienta de verificación de drift (conteos/hashes MD5) y reconciliación
por lotes entre el maestro `adn` y una o varias sucursales `ADNxxx`.

Por defecto opera en modo seguro `dry-run` (solo reporta diferencias y
las registra en `adn_sync_drift_log`). Use `--apply` para sincronizar
faltantes/diferencias mediante INSERT ... ON DUPLICATE KEY UPDATE.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import pymysql

ProgressCallback = Callable[[float, int, int, str], None]

from worker.branch_tables import get_branch_tables, resolve_dynamic_table_spec
from worker.config import Settings
from worker.db import branch_bypass_session, connect_mariadb, quote_ident
from worker.fk_resolver import (
    get_primary_or_unique_key,
    sync_all_fk_parents,
)
from worker.metadata import MASTER_TABLES, TABLE_SPECS_BY_NAME, TableSpec
from worker.routing import (
    is_client_allowed_for_branch,
    is_vendor_allowed_for_branch,
    load_clirutas_vendors,
    load_external_branch_map,
    load_vendor_external_map,
)
from worker.schema_inspector import SchemaInspector


@dataclass
class DriftReport:
    suc_codigo: str
    schema_destino: str
    tabla: str
    conteo_origen: int
    conteo_destino: int
    faltantes_destino: int
    extra_destino: int
    diferencias_hash: int
    reconciliados: int = 0
    schema_diff: Optional[Dict[str, List[str]]] = None

    @property
    def diferencia_conteo(self) -> int:
        return self.conteo_origen - self.conteo_destino

    @property
    def has_drift(self) -> bool:
        return (
            self.faltantes_destino > 0
            or self.extra_destino > 0
            or self.diferencias_hash > 0
        )


def _row_hash(row: Dict[str, Any], cols: Sequence[str]) -> str:
    row_ci = {k.lower(): v for k, v in row.items()}
    h = hashlib.md5()
    for c in cols:
        val = row_ci.get(c.lower())
        part = "<NULL>" if val is None else str(val)
        h.update(part.encode("latin1", errors="replace"))
        h.update(b"\x1f")
    return h.hexdigest()


def _pk_tuple(row: Dict[str, Any], pk_cols: Sequence[str]) -> Tuple[Any, ...]:
    row_ci = {k.lower(): v for k, v in row.items()}
    return tuple(row_ci.get(c.lower()) for c in pk_cols)


def check_and_reconcile_table(
    conn: pymysql.Connection,
    inspector: SchemaInspector,
    source_schema: str,
    suc_codigo: str,
    dest_schema: str,
    spec: TableSpec,
    apply_fixes: bool = False,
    batch_size: int = 200,
) -> DriftReport:
    rep_cols = inspector.get_replicable_columns(conn, source_schema, dest_schema, spec.name)
    schema_diff = inspector.compare_schemas(conn, source_schema, dest_schema, spec.name)

    col_sql = ", ".join(quote_ident(c) for c in rep_cols)
    with conn.cursor() as cur:
        if spec.name.lower() == "adn_clientes":
            ext_map = load_external_branch_map(conn, source_schema)
            external_strict = False
            try:
                cur.execute(
                    "SELECT VALOR FROM adn_sync_config WHERE CLAVE = 'SINCRO_EXTERNAL_ENABLED' LIMIT 1"
                )
                cfg_r = cur.fetchone()
                if cfg_r is not None:
                    external_strict = str(cfg_r.get("VALOR", "0")) == "1"
            except pymysql.MySQLError:
                external_strict = False

            vendor_ext_map = load_vendor_external_map(conn, source_schema) if external_strict else {}
            clirutas_vendors = load_clirutas_vendors(conn, source_schema) if external_strict else set()

            src_cols_all = {c.name.lower() for c in inspector.get_columns(conn, source_schema, spec.name)}
            select_cols = list(rep_cols)
            for extra_col in ("CLT_EMP_ASOCIADAS", "CLT_VEN_CODIGO"):
                if extra_col.lower() in src_cols_all and all(c.lower() != extra_col.lower() for c in select_cols):
                    select_cols.append(extra_col)
            src_col_sql = ", ".join(quote_ident(c) for c in select_cols)
            cur.execute(
                f"SELECT {src_col_sql} FROM {quote_ident(source_schema)}.{quote_ident(spec.name)}"
            )
            raw_src_rows = cur.fetchall()
            src_rows = [
                r for r in raw_src_rows
                if is_client_allowed_for_branch(
                    r,
                    dest_schema,
                    ext_map,
                    external_strict=external_strict,
                    vendor_ext_map=vendor_ext_map,
                    clirutas_vendors=clirutas_vendors,
                )[0]
            ]
        elif spec.name.lower() == "adn_vendedores":
            ext_map = load_external_branch_map(conn, source_schema)
            src_cols_all = {c.name.lower() for c in inspector.get_columns(conn, source_schema, spec.name)}
            select_cols = list(rep_cols)
            if "ven_id_enterprise_external" in src_cols_all and all(
                c.lower() != "ven_id_enterprise_external" for c in select_cols
            ):
                select_cols.append("VEN_ID_ENTERPRISE_EXTERNAL")
            src_col_sql = ", ".join(quote_ident(c) for c in select_cols)
            cur.execute(
                f"SELECT {src_col_sql} FROM {quote_ident(source_schema)}.{quote_ident(spec.name)}"
            )
            raw_src_rows = cur.fetchall()
            src_rows = [
                r for r in raw_src_rows
                if is_vendor_allowed_for_branch(r, dest_schema, ext_map)[0]
            ]
        else:
            cur.execute(
                f"SELECT {col_sql} FROM {quote_ident(source_schema)}.{quote_ident(spec.name)}"
            )
            src_rows = cur.fetchall()

        cur.execute(
            f"SELECT {col_sql} FROM {quote_ident(dest_schema)}.{quote_ident(spec.name)}"
        )
        dst_rows = cur.fetchall()

    src_map = {_pk_tuple(r, spec.pk_columns): r for r in src_rows}
    dst_map = {_pk_tuple(r, spec.pk_columns): r for r in dst_rows}

    missing_keys = [k for k in src_map if k not in dst_map]
    extra_keys = [k for k in dst_map if k not in src_map]
    diff_keys = [
        k
        for k in src_map
        if k in dst_map and _row_hash(src_map[k], rep_cols) != _row_hash(dst_map[k], rep_cols)
    ]

    reconciliados = 0
    if apply_fixes and (missing_keys or diff_keys):
        to_fix = missing_keys + diff_keys
        pk_lower = {c.lower() for c in spec.pk_columns}
        placeholders = ", ".join(["%s"] * len(rep_cols))
        upd_cols = [c for c in rep_cols if c.lower() not in pk_lower]
        if upd_cols:
            upd_sql = ", ".join(
                f"{quote_ident(c)} = VALUES({quote_ident(c)})" for c in upd_cols
            )
            upsert = (
                f"INSERT INTO {quote_ident(dest_schema)}.{quote_ident(spec.name)} ({col_sql}) "
                f"VALUES ({placeholders}) ON DUPLICATE KEY UPDATE {upd_sql}"
            )
        else:
            upsert = (
                f"INSERT IGNORE INTO {quote_ident(dest_schema)}.{quote_ident(spec.name)} ({col_sql}) "
                f"VALUES ({placeholders})"
            )

        with branch_bypass_session(conn):
            for i in range(0, len(to_fix), batch_size):
                chunk = to_fix[i : i + batch_size]
                batch_vals = []
                for key in chunk:
                    row_ci = {k.lower(): v for k, v in src_map[key].items()}
                    batch_vals.append([row_ci.get(c.lower()) for c in rep_cols])
                with conn.cursor() as cur:
                    cur.executemany(upsert, batch_vals)
                conn.commit()
                reconciliados += len(chunk)

    report = DriftReport(
        suc_codigo=suc_codigo,
        schema_destino=dest_schema,
        tabla=spec.name,
        conteo_origen=len(src_rows),
        conteo_destino=len(dst_rows),
        faltantes_destino=len(missing_keys),
        extra_destino=len(extra_keys),
        diferencias_hash=len(diff_keys),
        reconciliados=reconciliados,
        schema_diff=schema_diff,
    )

    detalle = {
        "schema_diff": schema_diff,
        "reconciliados": reconciliados,
        "apply_fixes": apply_fixes,
        "missing_sample": [str(k) for k in missing_keys[:10]],
        "diff_sample": [str(k) for k in diff_keys[:10]],
    }
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO adn_sync_drift_log
              (SUC_CODIGO, TABLA, CONTEO_ORIGEN, CONTEO_DESTINO, DIFERENCIA,
               FALTANTES_DESTINO, EXTRA_DESTINO, DIFERENCIAS_HASH, DETALLE_JSON)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                suc_codigo,
                spec.name,
                report.conteo_origen,
                report.conteo_destino,
                report.diferencia_conteo,
                report.faltantes_destino,
                report.extra_destino,
                report.diferencias_hash,
                json.dumps(detalle, ensure_ascii=False),
            ),
        )
    conn.commit()
    return report


def list_available_schemas(settings: Settings) -> List[str]:
    """Lista los esquemas de usuario disponibles en MariaDB (Sitio A / Sitio B)."""
    excluded = {"information_schema", "performance_schema", "mysql", "sys"}
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW DATABASES")
            rows = cur.fetchall()
        names = [
            str(list(r.values())[0])
            for r in rows
            if str(list(r.values())[0]).lower() not in excluded
        ]
        return sorted(names)
    finally:
        conn.close()


def _resolve_table_spec(
    conn: pymysql.Connection, source_schema: str, table_name: str
) -> TableSpec:
    """
    Retorna el TableSpec curado si es una de las 12 tablas maestras;
    en caso contrario construye uno dinámicamente leyendo su PK/UNIQUE real.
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
        notes="Tabla seleccionada dinámicamente desde la interfaz",
    )


def run_forced_ab_sync(
    settings: Settings,
    source_schema: str,
    dest_schema: str,
    table_names: Optional[Sequence[str]] = None,
    apply_fixes: bool = False,
    sync_fk_parents: bool = True,
    fk_parent_tables: Optional[Sequence[str]] = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> List[DriftReport]:
    """
    Replicación forzada controlada desde un esquema Origen (Sitio A)
    hacia un esquema Destino (Sitio B), soportando CUALQUIER tabla de la BD
    y una selección explícita de tablas heredadas (FK).
    """
    if source_schema.strip().lower() == dest_schema.strip().lower():
        raise ValueError("El Sitio A (origen) y el Sitio B (destino) no pueden ser el mismo esquema.")

    conn = connect_mariadb(settings, schema=source_schema, autocommit=False)
    inspector = SchemaInspector()
    reports: List[DriftReport] = []
    try:
        if table_names:
            tables = [_resolve_table_spec(conn, source_schema, t) for t in table_names]
            # Ordenar tablas maestras primero según su orden topológico
            tables.sort(key=lambda sp: (sp.order, sp.name.lower()))
        else:
            tables = list(MASTER_TABLES)

        total = len(tables)
        if total == 0:
            if progress_callback:
                progress_callback(1.0, 0, 0, "Sin tablas seleccionadas.")
            return []

        if apply_fixes and sync_fk_parents:
            sync_all_fk_parents(
                conn,
                inspector,
                source_schema=source_schema,
                dest_schema=dest_schema,
                target_tables=[t.name for t in tables],
                only_parents=fk_parent_tables,
                progress_cb=(
                    (lambda msg: progress_callback(0.02, 0, total, msg))
                    if progress_callback
                    else None
                ),
            )

        for idx, spec in enumerate(tables, start=1):
            if progress_callback:
                pct = (idx - 1) / total
                action = "Replicando" if apply_fixes else "Analizando"
                progress_callback(
                    pct, idx - 1, total,
                    f"{action} {spec.name} ({source_schema} → {dest_schema}) [{idx}/{total}]..."
                )
            rep = check_and_reconcile_table(
                conn=conn,
                inspector=inspector,
                source_schema=source_schema,
                suc_codigo=dest_schema.upper(),
                dest_schema=dest_schema,
                spec=spec,
                apply_fixes=apply_fixes,
            )
            reports.append(rep)
            if progress_callback:
                pct = idx / total
                progress_callback(
                    pct, idx, total,
                    f"Completado {spec.name} | falt={rep.faltantes_destino} diff={rep.diferencias_hash} fix={rep.reconciliados}"
                )
        return reports
    finally:
        conn.close()


def run_drift_check(
    settings: Settings,
    branch_codes: Optional[Sequence[str]] = None,
    table_names: Optional[Sequence[str]] = None,
    apply_fixes: bool = False,
    sync_fk_parents: bool = True,
    progress_callback: Optional[ProgressCallback] = None,
) -> List[DriftReport]:
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=False)
    inspector = SchemaInspector()
    reports: List[DriftReport] = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT SUC_CODIGO, SCHEMA_DESTINO FROM adn_sucursales_sync ORDER BY PRIORIDAD ASC"
            )
            branches = cur.fetchall()

        wanted_branches = {b.upper() for b in (branch_codes or [])}
        wanted_tables = {t.lower() for t in (table_names or [])}

        selected_branches = [
            br for br in branches
            if not wanted_branches or str(br["SUC_CODIGO"]).upper() in wanted_branches
        ]
        # Construir lista de tablas por sucursal (usa adn_sucursal_tablas_sync si existe)
        branch_tables_map: Dict[str, List[TableSpec]] = {}
        for br in selected_branches:
            code = str(br["SUC_CODIGO"])
            if wanted_tables:
                specs = [
                    resolve_dynamic_table_spec(conn, settings.db_source_schema, t)
                    for t in sorted(wanted_tables)
                ]
            else:
                try:
                    cfg_rows = get_branch_tables(conn, code, only_active=True)
                except Exception:
                    cfg_rows = []
                if cfg_rows:
                    specs = [
                        resolve_dynamic_table_spec(conn, settings.db_source_schema, r.tabla)
                        for r in cfg_rows
                    ]
                else:
                    specs = list(MASTER_TABLES)
            specs.sort(key=lambda sp: (sp.order, sp.name.lower()))
            branch_tables_map[code] = specs

        total_steps = sum(len(v) for v in branch_tables_map.values())
        if total_steps == 0:
            if progress_callback:
                progress_callback(1.0, 0, 0, "Sin sucursales o tablas para evaluar.")
            return []

        done = 0
        for br in selected_branches:
            tables = branch_tables_map[str(br["SUC_CODIGO"])]
            if apply_fixes and sync_fk_parents:
                sync_all_fk_parents(
                    conn,
                    inspector,
                    source_schema=settings.db_source_schema,
                    dest_schema=br["SCHEMA_DESTINO"],
                    target_tables=[t.name for t in tables],
                    progress_cb=(
                        (lambda msg, b=br["SUC_CODIGO"], d=done: progress_callback(
                            d / total_steps, d, total_steps, f"{b} · {msg}"
                        ))
                        if progress_callback
                        else None
                    ),
                )
            for spec in tables:
                if progress_callback:
                    action = "Reconciliando" if apply_fixes else "Verificando"
                    progress_callback(
                        done / total_steps,
                        done,
                        total_steps,
                        f"{action} {br['SUC_CODIGO']} · {spec.name} [{done + 1}/{total_steps}]...",
                    )
                rep = check_and_reconcile_table(
                    conn=conn,
                    inspector=inspector,
                    source_schema=settings.db_source_schema,
                    suc_codigo=br["SUC_CODIGO"],
                    dest_schema=br["SCHEMA_DESTINO"],
                    spec=spec,
                    apply_fixes=apply_fixes,
                )
                reports.append(rep)
                done += 1
                if progress_callback:
                    progress_callback(
                        done / total_steps,
                        done,
                        total_steps,
                        f"Verificado {br['SUC_CODIGO']} · {spec.name} ({done}/{total_steps})",
                    )
        return reports
    finally:
        conn.close()
