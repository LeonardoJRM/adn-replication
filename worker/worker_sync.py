"""
Motor principal de replicación `adn-replication` (MariaDB 10.3.23).

Características clave:
  - Desacoplamiento total del COMMIT del maestro (lee de adn_sync_outbox).
  - Fan-out dinámico hacia sucursales activas en adn_sucursales_sync.
  - Aislamiento estricto de fallos por sucursal (un error en ADN003 no bloquea ADN001/ADN002).
  - Reintentos con backoff exponencial en adn_sync_estado_sucursal.
  - Orden topológico real (ORDEN_TOPOLOGICO ASC, EVENTO_ID ASC).
  - Idempotencia vía INSERT ... ON DUPLICATE KEY UPDATE excluyendo AUTO_INCREMENT.
  - Política segura de DELETE: nunca borra físicamente en sucursales (solo cuarentena).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pymysql

from worker.autonomous_engine import AutonomousDetector
from worker.branch_tables import get_active_tables_for_branch, resolve_dynamic_table_spec
from worker.config import Settings
from worker.db import branch_bypass_session, connect_mariadb, quote_ident
from worker.doccli_sync import sync_doccli_rules
from worker.fk_resolver import ensure_row_fk_parents
from worker.routing import (
    is_client_allowed_for_branch,
    is_vendor_allowed_for_branch,
    load_clirutas_vendors,
    load_external_branch_map,
    load_vendor_external_map,
)
from worker.schema_inspector import SchemaInspector


@dataclass
class BranchInfo:
    suc_codigo: str
    schema_destino: str
    max_reintentos: int
    bloquear_update: bool
    modo_piloto: bool


@dataclass
class WorkerStats:
    cycles: int = 0
    applied: int = 0
    skipped: int = 0
    quarantined: int = 0
    errors: int = 0
    last_cycle_at: str = ""
    last_error: str = ""
    running: bool = False


class ReplicationWorker:
    def __init__(
        self,
        settings: Settings,
        logger: Optional[logging.Logger] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        self.settings = settings
        self.logger = logger or logging.getLogger("adn_replication")
        self.stop_event = stop_event or threading.Event()
        self.inspector = SchemaInspector()
        self.detector = (
            AutonomousDetector(settings, self.inspector, logger=self.logger)
            if settings.autonomous_mode
            else None
        )
        self.stats = WorkerStats()
        self._conn: Optional[pymysql.Connection] = None
        self._last_doccli_sync_ts: float = 0.0

    def _get_conn(self) -> pymysql.Connection:
        if self._conn is None or not self._conn.open:
            self._conn = connect_mariadb(
                self.settings, schema=self.settings.db_source_schema, autocommit=False
            )
            return self._conn
        try:
            self._conn.ping(reconnect=True)
        except Exception:
            self._conn = connect_mariadb(
                self.settings, schema=self.settings.db_source_schema, autocommit=False
            )
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _read_global_config(self, conn: pymysql.Connection) -> Dict[str, str]:
        with conn.cursor() as cur:
            cur.execute("SELECT CLAVE, VALOR FROM adn_sync_config")
            return {r["CLAVE"]: r["VALOR"] for r in cur.fetchall()}

    def _update_heartbeat(self, conn: pymysql.Connection) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO adn_sync_config (CLAVE, VALOR, DESCRIPCION)
                VALUES ('HEARTBEAT_WORKER', %s, 'Último heartbeat del worker activo')
                ON DUPLICATE KEY UPDATE VALOR = VALUES(VALOR)
                """,
                (f"{self.settings.worker_id}@{ts}",),
            )
        conn.commit()

    def _load_active_branches(self, conn: pymysql.Connection) -> List[BranchInfo]:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT SUC_CODIGO, SCHEMA_DESTINO, MAX_REINTENTOS, BLOQUEAR_UPDATE, MODO_PILOTO
                FROM adn_sucursales_sync
                WHERE ACTIVO = 1 AND PAUSADO_MANUAL = 0
                ORDER BY PRIORIDAD ASC, SUC_CODIGO ASC
                """
            )
            rows = cur.fetchall()

        allowed = {b.upper() for b in self.settings.allowed_branches}
        branches: List[BranchInfo] = []
        for r in rows:
            code = str(r["SUC_CODIGO"]).upper()
            if allowed and code not in allowed:
                continue
            branches.append(
                BranchInfo(
                    suc_codigo=r["SUC_CODIGO"],
                    schema_destino=r["SCHEMA_DESTINO"],
                    max_reintentos=int(r["MAX_REINTENTOS"] or self.settings.max_retries),
                    bloquear_update=bool(r["BLOQUEAR_UPDATE"]),
                    modo_piloto=bool(r["MODO_PILOTO"]),
                )
            )
        return branches

    def _fan_out_pending_events(
        self, conn: pymysql.Connection, branches: Sequence[BranchInfo]
    ) -> int:
        """Crea filas en adn_sync_estado_sucursal para eventos nuevos del outbox."""
        if not branches:
            return 0
        created = 0
        with conn.cursor() as cur:
            for br in branches:
                cur.execute(
                    """
                    INSERT IGNORE INTO adn_sync_estado_sucursal (EVENTO_ID, SUC_CODIGO, ESTADO)
                    SELECT o.EVENTO_ID, %s, 'PENDIENTE'
                    FROM adn_sync_outbox o
                    WHERE o.ESTADO_GLOBAL IN ('PENDIENTE', 'PARCIAL')
                      AND o.OPERACION IN ('I', 'U', 'D')
                      AND NOT EXISTS (
                        SELECT 1
                        FROM adn_sync_estado_sucursal e
                        WHERE e.EVENTO_ID = o.EVENTO_ID
                          AND e.SUC_CODIGO = %s
                      )
                    ORDER BY o.ORDEN_TOPOLOGICO ASC, o.EVENTO_ID ASC
                    LIMIT %s
                    """,
                    (br.suc_codigo, br.suc_codigo, self.settings.batch_size),
                )
                created += cur.rowcount
        conn.commit()
        return created

    def _fetch_branch_queue(
        self, conn: pymysql.Connection, branch: BranchInfo
    ) -> List[Dict[str, Any]]:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                  o.EVENTO_ID,
                  o.TABLA,
                  o.OPERACION,
                  o.PK_JSON,
                  o.ORDEN_TOPOLOGICO,
                  e.INTENTOS
                FROM adn_sync_estado_sucursal e
                INNER JOIN adn_sync_outbox o ON o.EVENTO_ID = e.EVENTO_ID
                WHERE e.SUC_CODIGO = %s
                  AND e.ESTADO IN ('PENDIENTE', 'ERROR')
                  AND (e.NEXT_RETRY_AT IS NULL OR e.NEXT_RETRY_AT <= NOW(3))
                ORDER BY o.ORDEN_TOPOLOGICO ASC, o.EVENTO_ID ASC
                LIMIT %s
                """,
                (branch.suc_codigo, self.settings.batch_size),
            )
            return list(cur.fetchall())

    def _compute_backoff_seconds(self, intentos: int) -> float:
        exp = max(0, min(intentos, 12))
        delay = self.settings.backoff_base_sec * (2 ** exp)
        return min(delay, self.settings.backoff_max_sec)

    def _fetch_source_row(
        self, conn: pymysql.Connection, table: str, pk_dict: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        cols = list(pk_dict.keys())
        where_clause = " AND ".join(f"{quote_ident(c)} = %s" for c in cols)
        values = [pk_dict[c] for c in cols]
        sql = (
            f"SELECT * FROM {quote_ident(self.settings.db_source_schema)}.{quote_ident(table)} "
            f"WHERE {where_clause} LIMIT 1"
        )
        with conn.cursor() as cur:
            cur.execute(sql, values)
            return cur.fetchone()

    def _upsert_into_branch(
        self,
        conn: pymysql.Connection,
        dest_schema: str,
        table: str,
        row: Dict[str, Any],
        pk_cols: Sequence[str],
    ) -> Dict[str, Any]:
        rep_cols = self.inspector.get_replicable_columns(
            conn, self.settings.db_source_schema, dest_schema, table
        )
        if not rep_cols:
            raise RuntimeError(f"Sin columnas replicables entre adn.{table} y {dest_schema}.{table}")

        pk_lower = {c.lower() for c in pk_cols}
        col_list = ", ".join(quote_ident(c) for c in rep_cols)
        placeholders = ", ".join(["%s"] * len(rep_cols))
        update_cols = [c for c in rep_cols if c.lower() not in pk_lower]
        if update_cols:
            update_clause = ", ".join(
                f"{quote_ident(c)} = VALUES({quote_ident(c)})" for c in update_cols
            )
            sql = (
                f"INSERT INTO {quote_ident(dest_schema)}.{quote_ident(table)} ({col_list}) "
                f"VALUES ({placeholders}) "
                f"ON DUPLICATE KEY UPDATE {update_clause}"
            )
        else:
            sql = (
                f"INSERT IGNORE INTO {quote_ident(dest_schema)}.{quote_ident(table)} ({col_list}) "
                f"VALUES ({placeholders})"
            )

        # Match case-insensitively in case PyMySQL returns column names with different case
        row_ci = {k.lower(): v for k, v in row.items()}
        values = [row_ci.get(c.lower()) for c in rep_cols]

        t0 = time.perf_counter()
        with branch_bypass_session(conn):
            with conn.cursor() as cur:
                affected = cur.execute(sql, values)
                try:
                    sql_rendered = cur.mogrify(sql, values)
                except Exception:
                    sql_rendered = sql
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if affected == 1:
            action = "INSERT"
        elif affected == 2:
            action = "UPDATE"
        else:
            action = "UNCHANGED"

        # Mostrar sentencia SQL completa sin truncar
        sql_preview = sql_rendered
        return {
            "sql": sql_preview,
            "action": action,
            "rowcount": affected,
            "duration_ms": elapsed_ms,
        }

    def _delete_from_branch(
        self,
        conn: pymysql.Connection,
        dest_schema: str,
        table: str,
        pk_dict: Dict[str, Any],
    ) -> Dict[str, Any]:
        cols = list(pk_dict.keys())
        where_clause = " AND ".join(f"{quote_ident(c)} = %s" for c in cols)
        values = [pk_dict[c] for c in cols]
        sql = (
            f"DELETE FROM {quote_ident(dest_schema)}.{quote_ident(table)} "
            f"WHERE {where_clause}"
        )
        t0 = time.perf_counter()
        with branch_bypass_session(conn):
            with conn.cursor() as cur:
                affected = cur.execute(sql, values)
                try:
                    sql_rendered = cur.mogrify(sql, values)
                except Exception:
                    sql_rendered = sql
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "sql": sql_rendered,
            "action": "DELETE",
            "rowcount": affected,
            "duration_ms": elapsed_ms,
        }

    def _mark_event_status(
        self,
        conn: pymysql.Connection,
        evento_id: int,
        branch: BranchInfo,
        estado: str,
        intentos: int = 0,
        error_code: Optional[int] = None,
        error_msg: Optional[str] = None,
        next_retry_at: Optional[datetime] = None,
    ) -> None:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE adn_sync_estado_sucursal
                SET ESTADO = %s,
                    INTENTOS = %s,
                    LAST_ERROR_CODE = %s,
                    LAST_ERROR_MSG = %s,
                    NEXT_RETRY_AT = %s,
                    APPLIED_AT = IF(%s = 'APLICADO', NOW(3), APPLIED_AT)
                WHERE EVENTO_ID = %s AND SUC_CODIGO = %s
                """,
                (
                    estado,
                    intentos,
                    error_code,
                    error_msg[:4000] if error_msg else None,
                    next_retry_at,
                    estado,
                    evento_id,
                    branch.suc_codigo,
                ),
            )
            if estado == "APLICADO":
                cur.execute(
                    """
                    UPDATE adn_sucursales_sync
                    SET ULTIMO_EVENTO_OK = %s,
                        ULTIMO_SYNC_AT = NOW(),
                        ULTIMO_ERROR = NULL
                    WHERE SUC_CODIGO = %s
                    """,
                    (evento_id, branch.suc_codigo),
                )
            elif estado in ("ERROR", "ERROR_FATAL"):
                cur.execute(
                    """
                    UPDATE adn_sucursales_sync
                    SET ULTIMO_ERROR = %s,
                        ULTIMO_ERROR_AT = NOW()
                    WHERE SUC_CODIGO = %s
                    """,
                    ((error_msg or "")[:2000], branch.suc_codigo),
                )
        conn.commit()

    def _refresh_outbox_global_status(
        self, conn: pymysql.Connection, evento_ids: Sequence[int]
    ) -> None:
        if not evento_ids:
            return
        unique_ids = sorted(set(evento_ids))
        with conn.cursor() as cur:
            for eid in unique_ids:
                cur.execute(
                    """
                    SELECT
                      SUM(ESTADO IN ('PENDIENTE','ERROR')) AS pendientes,
                      SUM(ESTADO = 'APLICADO') AS aplicados,
                      SUM(ESTADO = 'ERROR_FATAL') AS fatales,
                      SUM(ESTADO = 'OMITIDO') AS omitidos
                    FROM adn_sync_estado_sucursal
                    WHERE EVENTO_ID = %s
                    """,
                    (eid,),
                )
                r = cur.fetchone() or {}
                pendientes = int(r.get("pendientes") or 0)
                aplicados = int(r.get("aplicados") or 0)
                fatales = int(r.get("fatales") or 0)
                omitidos = int(r.get("omitidos") or 0)

                if pendientes == 0 and fatales == 0 and (aplicados > 0 or omitidos > 0):
                    new_state = "COMPLETADO"
                elif fatales > 0 and pendientes == 0 and aplicados == 0:
                    new_state = "ERROR_FATAL"
                elif aplicados > 0 and (pendientes > 0 or fatales > 0):
                    new_state = "PARCIAL"
                else:
                    continue

                cur.execute(
                    "UPDATE adn_sync_outbox SET ESTADO_GLOBAL = %s WHERE EVENTO_ID = %s",
                    (new_state, eid),
                )
        conn.commit()

    def _process_branch(
        self,
        conn: pymysql.Connection,
        branch: BranchInfo,
        propagar_update: bool,
        external_strict: bool = False,
    ) -> Tuple[int, int, int, List[int]]:
        """
        Procesa un lote para UNA sucursal.
        Cualquier excepción queda aislada a esta sucursal.
        """
        allowed_tables = None
        try:
            allowed_tables = get_active_tables_for_branch(
                conn, branch.suc_codigo, fallback_to_masters=True
            )
        except Exception:
            allowed_tables = None

        ext_branch_map = load_external_branch_map(conn, self.settings.db_source_schema)
        vendor_ext_map = (
            load_vendor_external_map(conn, self.settings.db_source_schema)
            if external_strict
            else {}
        )
        clirutas_vendors = (
            load_clirutas_vendors(conn, self.settings.db_source_schema)
            if external_strict
            else set()
        )

        events = self._fetch_branch_queue(conn, branch)
        if not events:
            return 0, 0, 0, []

        applied = skipped = errors = 0
        touched_ids: List[int] = []

        for ev in events:
            if self.stop_event.is_set():
                break

            evento_id = int(ev["EVENTO_ID"])
            table = str(ev["TABLA"]).lower()
            op = str(ev["OPERACION"]).upper()
            intentos = int(ev["INTENTOS"] or 0)
            touched_ids.append(evento_id)

            try:
                if allowed_tables is not None and table not in allowed_tables:
                    self._mark_event_status(
                        conn,
                        evento_id,
                        branch,
                        "OMITIDO",
                        intentos,
                        error_msg=f"Tabla {table} no está configurada para {branch.suc_codigo}",
                    )
                    skipped += 1
                    continue

                if op == "D":
                    del_policy = "QUARANTINE"
                    if self.detector is not None:
                        st_tbl = self.detector.store.get_table_state(table)
                        if st_tbl is not None:
                            del_policy = st_tbl.delete_policy

                    if del_policy == "ALLOW_DELETE":
                        pk_dict = json.loads(ev["PK_JSON"])
                        if self.settings.dry_run:
                            self.logger.info(f"[DRY-RUN] {branch.suc_codigo} <- DELETE {table} PK={pk_dict}")
                            applied += 1
                            continue
                        exec_info = self._delete_from_branch(conn, branch.schema_destino, table, pk_dict)
                        conn.commit()
                        self._mark_event_status(conn, evento_id, branch, "APLICADO", intentos + 1)
                        applied += 1
                        self.stats.applied += 1
                        self.logger.info(
                            f"Aplicado D {table} -> {branch.suc_codigo} "
                            f"(evento={evento_id}, sql_accion=DELETE, filas={exec_info['rowcount']}, {exec_info['duration_ms']}ms)\n"
                            f"         SQL> {exec_info['sql']}",
                            extra={
                                "extra_fields": {
                                    "sucursal": branch.suc_codigo,
                                    "tabla": table,
                                    "op": "D",
                                    "evento_id": evento_id,
                                    "sql_action": "DELETE",
                                    "rowcount": exec_info["rowcount"],
                                    "duration_ms": exec_info["duration_ms"],
                                    "sql": exec_info["sql"],
                                }
                            },
                        )
                        continue
                    elif del_policy == "IGNORE":
                        self._mark_event_status(
                            conn, evento_id, branch, "OMITIDO", intentos,
                            error_msg="DELETE ignorado por política IGNORE de la tabla",
                        )
                        skipped += 1
                        continue
                    else:
                        self._mark_event_status(conn, evento_id, branch, "CUARENTENA", intentos)
                        self.stats.quarantined += 1
                        skipped += 1
                        continue

                if op == "U" and (not propagar_update or branch.bloquear_update):
                    self._mark_event_status(
                        conn,
                        evento_id,
                        branch,
                        "OMITIDO",
                        intentos,
                        error_msg="UPDATE omitido por política de configuración",
                    )
                    skipped += 1
                    continue

                spec = resolve_dynamic_table_spec(conn, self.settings.db_source_schema, table)
                pk_dict = json.loads(ev["PK_JSON"])
                row = self._fetch_source_row(conn, spec.name, pk_dict)

                if row is None:
                    self._mark_event_status(
                        conn,
                        evento_id,
                        branch,
                        "OMITIDO",
                        intentos,
                        error_msg="Registro no encontrado en maestro (posible DELETE posterior)",
                    )
                    skipped += 1
                    continue

                # Enrutamiento selectivo de adn_clientes según CLT_EMP_ASOCIADAS + adn_sincro_external
                # (+ correlación estricta con adn_vendedores/adn_clirutas si external_strict está activo)
                if spec.name.lower() == "adn_clientes":
                    allowed, reason = is_client_allowed_for_branch(
                        row,
                        branch.schema_destino,
                        ext_branch_map,
                        external_strict=external_strict,
                        vendor_ext_map=vendor_ext_map,
                        clirutas_vendors=clirutas_vendors,
                    )
                    if not allowed:
                        self._mark_event_status(
                            conn,
                            evento_id,
                            branch,
                            "OMITIDO",
                            intentos,
                            error_msg=reason,
                        )
                        self.logger.info(
                            f"[RUTEO CLIENTE] {branch.suc_codigo} omitido (evento={evento_id}): {reason}"
                        )
                        skipped += 1
                        continue

                # Enrutamiento selectivo de adn_vendedores según VEN_ID_ENTERPRISE_EXTERNAL
                if spec.name.lower() == "adn_vendedores":
                    allowed, reason = is_vendor_allowed_for_branch(
                        row, branch.schema_destino, ext_branch_map
                    )
                    if not allowed:
                        self._mark_event_status(
                            conn,
                            evento_id,
                            branch,
                            "OMITIDO",
                            intentos,
                            error_msg=reason,
                        )
                        self.logger.info(
                            f"[RUTEO VENDEDOR] {branch.suc_codigo} omitido (evento={evento_id}): {reason}"
                        )
                        skipped += 1
                        continue

                if self.settings.dry_run:
                    self.logger.info(
                        f"[DRY-RUN] {branch.suc_codigo} <- {op} {spec.name} PK={pk_dict}"
                    )
                    applied += 1
                    continue

                if not spec.has_natural_key:
                    self.logger.warning(
                        f"{spec.name} usa clave AUTO_INCREMENT (UBI_ID); replicando con riesgo controlado en {branch.suc_codigo}."
                    )

                try:
                    exec_info = self._upsert_into_branch(
                        conn, branch.schema_destino, spec.name, row, spec.pk_columns
                    )
                except pymysql.MySQLError as fk_exc:
                    if fk_exc.args and fk_exc.args[0] == 1452:
                        conn.rollback()
                        healed = ensure_row_fk_parents(
                            conn,
                            self.inspector,
                            self.settings.db_source_schema,
                            branch.schema_destino,
                            spec.name,
                            row,
                            logger=self.logger,
                        )
                        if healed > 0:
                            self.logger.info(
                                f"[AUTO-FK] Insertadas {healed} filas padre auxiliares para {spec.name} -> {branch.suc_codigo}"
                            )
                            exec_info = self._upsert_into_branch(
                                conn, branch.schema_destino, spec.name, row, spec.pk_columns
                            )
                        else:
                            raise
                    else:
                        raise
                conn.commit()
                self._mark_event_status(conn, evento_id, branch, "APLICADO", intentos + 1)
                applied += 1
                self.stats.applied += 1
                self.logger.info(
                    f"Aplicado {op} {spec.name} -> {branch.suc_codigo} "
                    f"(evento={evento_id}, sql_accion={exec_info['action']}, filas={exec_info['rowcount']}, {exec_info['duration_ms']}ms)\n"
                    f"         SQL> {exec_info['sql']}",
                    extra={
                        "extra_fields": {
                            "sucursal": branch.suc_codigo,
                            "tabla": spec.name,
                            "op": op,
                            "evento_id": evento_id,
                            "sql_action": exec_info["action"],
                            "rowcount": exec_info["rowcount"],
                            "duration_ms": exec_info["duration_ms"],
                            "sql": exec_info["sql"],
                        }
                    },
                )
            except pymysql.MySQLError as exc:
                conn.rollback()
                err_code = exc.args[0] if exc.args else None
                err_msg = str(exc)
                new_intentos = intentos + 1
                is_fatal = new_intentos >= branch.max_reintentos
                next_retry = None if is_fatal else (
                    datetime.now() + timedelta(seconds=self._compute_backoff_seconds(new_intentos))
                )
                self._mark_event_status(
                    conn,
                    evento_id,
                    branch,
                    "ERROR_FATAL" if is_fatal else "ERROR",
                    new_intentos,
                    error_code=err_code,
                    error_msg=err_msg,
                    next_retry_at=next_retry,
                )
                errors += 1
                self.stats.errors += 1
                self.stats.last_error = f"{branch.suc_codigo}/{table}: {err_msg[:200]}"
                self.logger.error(
                    f"Error en {branch.suc_codigo} ({table}, evento={evento_id}, intento={new_intentos}): {err_msg}",
                    extra={
                        "extra_fields": {
                            "sucursal": branch.suc_codigo,
                            "tabla": table,
                            "evento_id": evento_id,
                            "error_code": err_code,
                            "fatal": is_fatal,
                        }
                    },
                )
                # Romper solo el lote de esta sucursal para respetar orden topológico dentro de ella;
                # las demás sucursales continúan sin interrupción.
                break
            except Exception as exc:
                conn.rollback()
                err_msg = str(exc)
                new_intentos = intentos + 1
                is_fatal = new_intentos >= branch.max_reintentos
                next_retry = None if is_fatal else (
                    datetime.now() + timedelta(seconds=self._compute_backoff_seconds(new_intentos))
                )
                self._mark_event_status(
                    conn,
                    evento_id,
                    branch,
                    "ERROR_FATAL" if is_fatal else "ERROR",
                    new_intentos,
                    error_msg=err_msg,
                    next_retry_at=next_retry,
                )
                errors += 1
                self.stats.errors += 1
                self.stats.last_error = f"{branch.suc_codigo}/{table}: {err_msg[:200]}"
                self.logger.exception(
                    f"Excepción inesperada en {branch.suc_codigo} (evento={evento_id}): {err_msg}"
                )
                break

        self.stats.skipped += skipped
        return applied, skipped, errors, touched_ids

    def run_once(self) -> Dict[str, Any]:
        conn = self._get_conn()
        cfg = self._read_global_config(conn)
        self._update_heartbeat(conn)

        if cfg.get("SYNC_ENABLED", "1") != "1":
            return {"status": "paused", "applied": 0, "skipped": 0, "errors": 0}

        # Motor autónomo sin triggers: evalúa CHECKSUM TABLE / hashes en SQLite
        detect_summary: Dict[str, Any] = {}
        if self.detector is not None:
            detect_summary = self.detector.scan_due_tables(conn)
            auto_heal_cfg = cfg.get("AUTO_HEAL_ENABLED")
            auto_heal_override = None if auto_heal_cfg is None else (auto_heal_cfg == "1")
            self.detector.maybe_run_deep_audit(auto_heal_override=auto_heal_override)

        propagar_update = cfg.get("PROPAGAR_UPDATE", "1") == "1"
        ext_cfg = cfg.get("SINCRO_EXTERNAL_ENABLED")
        external_strict = (
            self.settings.sincro_external_enabled if ext_cfg is None else (ext_cfg == "1")
        )
        branches = self._load_active_branches(conn)
        if not branches:
            return {"status": "no_branches", "applied": 0, "skipped": 0, "errors": 0, "detect": detect_summary}

        self._fan_out_pending_events(conn, branches)

        total_applied = total_skipped = total_errors = 0
        all_touched: List[int] = []

        for branch in branches:
            if self.stop_event.is_set():
                break
            a, s, e, touched = self._process_branch(
                conn, branch, propagar_update, external_strict=external_strict
            )
            total_applied += a
            total_skipped += s
            total_errors += e
            all_touched.extend(touched)

        # Sincronización periódica opcional de Documentos / CXC (sucursales -> master)
        if cfg.get("DOCCLI_AUTO_SYNC", "0") == "1":
            try:
                doc_int = max(10, int(float(cfg.get("DOCCLI_INTERVAL_SEC") or 60)))
            except ValueError:
                doc_int = 60
            now_ts = time.time()
            if (now_ts - self._last_doccli_sync_ts) >= doc_int:
                self._last_doccli_sync_ts = now_ts
                try:
                    doc_res = sync_doccli_rules(self.settings, dry_run=self.settings.dry_run)
                    if doc_res["synced"] > 0 or doc_res["movcli_synced"] > 0 or doc_res["errors"] > 0:
                        self.logger.info(
                            f"[DOCCLI AUTO] doccli={doc_res['synced']} | movcli={doc_res['movcli_synced']} | "
                            f"pend={doc_res['pending']} | err={doc_res['errors']} (cada {doc_int}s)"
                        )
                except Exception as exc:
                    self.logger.error(f"[DOCCLI AUTO] Error ejecutando sincronización periódica: {exc}")

        if not self.settings.dry_run and all_touched:
            self._refresh_outbox_global_status(conn, all_touched)

        self.stats.cycles += 1
        self.stats.last_cycle_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return {
            "status": "ok",
            "branches": [b.suc_codigo for b in branches],
            "detect": detect_summary,
            "applied": total_applied,
            "skipped": total_skipped,
            "errors": total_errors,
        }

    def run_forever(self) -> None:
        self.stats.running = True
        self.logger.info(
            f"Worker iniciado (id={self.settings.worker_id}, dry_run={self.settings.dry_run}, poll={self.settings.poll_interval_sec}s)"
        )
        try:
            while not self.stop_event.is_set():
                try:
                    self.run_once()
                except Exception as exc:
                    self.stats.errors += 1
                    self.stats.last_error = str(exc)[:200]
                    self.logger.exception(f"Error en ciclo principal del worker: {exc}")
                    self.close()
                self.stop_event.wait(self.settings.poll_interval_sec)
        finally:
            self.stats.running = False
            self.close()
            self.logger.info("Worker detenido correctamente.")
