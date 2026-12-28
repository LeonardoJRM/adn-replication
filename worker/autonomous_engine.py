"""
Motor autónomo SIN triggers para adn-replication (MariaDB 10.3.23).

Estrategia híbrida:
  1. Compuerta rápida por tabla: `CHECKSUM TABLE adn.<tabla>` (cero cambios a ADN).
  2. Primer arranque: baseline silencioso en SQLite (captura hashes sin sobrescribir
     sucursales masivamente).
  3. Detección de cambios: solo cuando el checksum cambia (o en escaneo forzado),
     calcula hashes de filas y compara contra SQLite para detectar I / U / D.
  4. Encolado desacoplado:
       - I / U -> `adn_sync_outbox` (`PENDIENTE`)
       - D     -> `adn_sync_outbox` (`CUARENTENA`) + `adn_sync_delete_audit` (`PENDIENTE`)
  5. Auditoría profunda periódica (auto-sanación configurable cada N segundos).
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pymysql

from worker.branch_tables import get_all_active_monitored_tables, resolve_dynamic_table_spec
from worker.config import Settings
from worker.db import quote_ident
from worker.metadata import TableSpec
from worker.reconcile import run_drift_check
from worker.schema_inspector import SchemaInspector
from worker.snapshot_store import DiffItem, SnapshotStore


def _compute_pk_and_row_hash(
    row: Dict[str, Any],
    pk_cols: Sequence[str],
    hash_cols: Sequence[str],
) -> Tuple[str, str, str]:
    row_ci = {k.lower(): v for k, v in row.items()}
    pk_dict = {c: row_ci.get(c.lower()) for c in pk_cols}
    pk_json = json.dumps(pk_dict, ensure_ascii=False, default=str, sort_keys=True)
    pk_hash = hashlib.md5(pk_json.encode("utf-8", errors="replace")).hexdigest()

    h = hashlib.md5()
    for c in hash_cols:
        val = row_ci.get(c.lower())
        part = "<NULL>" if val is None else str(val)
        h.update(part.encode("latin1", errors="replace"))
        h.update(b"\x1f")
    return pk_hash, pk_json, h.hexdigest()


class AutonomousDetector:
    def __init__(
        self,
        settings: Settings,
        inspector: SchemaInspector,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.settings = settings
        self.inspector = inspector
        self.logger = logger or logging.getLogger("adn_replication")
        self.store = SnapshotStore(settings.snapshot_db_path)
        self._last_deep_audit_ts: float = time.time()

    def _get_table_checksum(self, conn: pymysql.Connection, table_name: str) -> Optional[str]:
        fq = f"{quote_ident(self.settings.db_source_schema)}.{quote_ident(table_name)}"
        with conn.cursor() as cur:
            cur.execute(f"CHECKSUM TABLE {fq}")
            row = cur.fetchone()
        if not row:
            return None
        val = row.get("Checksum")
        return None if val is None else str(val)

    def _fetch_table_hashes(
        self, conn: pymysql.Connection, spec: TableSpec
    ) -> Dict[str, Tuple[str, str]]:
        src_cols = self.inspector.get_columns(conn, self.settings.db_source_schema, spec.name)
        excluded = {c.lower() for c in spec.auto_increment_columns} if spec.has_natural_key else set()
        hash_cols = [c.name for c in src_cols if c.name.lower() not in excluded]
        col_sql = ", ".join(quote_ident(c) for c in hash_cols)
        fq = f"{quote_ident(self.settings.db_source_schema)}.{quote_ident(spec.name)}"

        rows_map: Dict[str, Tuple[str, str]] = {}
        with conn.cursor() as cur:
            cur.execute(f"SELECT {col_sql} FROM {fq}")
            for row in cur.fetchall():
                pk_h, pk_j, r_h = _compute_pk_and_row_hash(row, spec.pk_columns, hash_cols)
                rows_map[pk_h] = (pk_j, r_h)
        return rows_map

    def _enqueue_events(
        self,
        conn: pymysql.Connection,
        spec: TableSpec,
        inserts: List[DiffItem],
        updates: List[DiffItem],
        deletes: List[DiffItem],
        delete_policy: str = "QUARANTINE",
    ) -> None:
        if not (inserts or updates or deletes):
            return
        policy = delete_policy.strip().upper()
        with conn.cursor() as cur:
            for item in inserts:
                cur.execute(
                    """
                    INSERT INTO adn_sync_outbox
                      (TABLA, OPERACION, PK_JSON, ORDEN_TOPOLOGICO, ORIGEN_USUARIO, ESTADO_GLOBAL)
                    VALUES (%s, 'I', %s, %s, 'AUTONOMOUS', 'PENDIENTE')
                    """,
                    (spec.name, item.pk_json, spec.order),
                )
            for item in updates:
                cur.execute(
                    """
                    INSERT INTO adn_sync_outbox
                      (TABLA, OPERACION, PK_JSON, ORDEN_TOPOLOGICO, ORIGEN_USUARIO, ESTADO_GLOBAL)
                    VALUES (%s, 'U', %s, %s, 'AUTONOMOUS', 'PENDIENTE')
                    """,
                    (spec.name, item.pk_json, spec.order),
                )
            if deletes:
                if policy == "IGNORE":
                    self.logger.info(
                        f"[DELETE IGNORADO] {spec.name}: {len(deletes)} eliminaciones omitidas por política IGNORE."
                    )
                elif policy == "ALLOW_DELETE":
                    for item in deletes:
                        cur.execute(
                            """
                            INSERT INTO adn_sync_outbox
                              (TABLA, OPERACION, PK_JSON, ORDEN_TOPOLOGICO, ORIGEN_USUARIO, ESTADO_GLOBAL)
                            VALUES (%s, 'D', %s, %s, 'AUTONOMOUS', 'PENDIENTE')
                            """,
                            (spec.name, item.pk_json, spec.order),
                        )
                else:
                    for item in deletes:
                        cur.execute(
                            """
                            INSERT INTO adn_sync_outbox
                              (TABLA, OPERACION, PK_JSON, ORDEN_TOPOLOGICO, ORIGEN_USUARIO, ESTADO_GLOBAL)
                            VALUES (%s, 'D', %s, %s, 'AUTONOMOUS', 'CUARENTENA')
                            """,
                            (spec.name, item.pk_json, spec.order),
                        )
                        evento_id = cur.lastrowid
                        cur.execute(
                            """
                            INSERT INTO adn_sync_delete_audit
                              (EVENTO_ID, TABLA, PK_JSON, ORIGEN_USUARIO, ESTADO_REVISION)
                            VALUES (%s, %s, %s, 'AUTONOMOUS', 'PENDIENTE')
                            """,
                            (evento_id, spec.name, item.pk_json),
                        )
        conn.commit()

    def scan_due_tables(
        self, conn: pymysql.Connection, force_all: bool = False
    ) -> Dict[str, Any]:
        """
        Evalúa todas las tablas cuyo intervalo haya vencido.
        Retorna resumen de detecciones del ciclo.
        """
        now = time.time()
        # Descubrir dinámicamente las tablas configuradas entre todas las sucursales activas
        dynamic_monitored: Optional[Dict[str, int]] = None
        try:
            dm = get_all_active_monitored_tables(conn)
            if dm:
                dynamic_monitored = {k.lower(): v for k, v in dm.items()}
                for tbl_name, interval_sec in dynamic_monitored.items():
                    self.store.ensure_table_registered(tbl_name, interval_sec=interval_sec)
        except Exception:
            dynamic_monitored = None

        states = self.store.get_all_table_states()
        summary = {
            "checked": 0,
            "changed_tables": 0,
            "baselines_created": 0,
            "enqueued_i": 0,
            "enqueued_u": 0,
            "quarantined_d": 0,
        }

        for st in states:
            tbl_low = st.table_name.lower()
            if dynamic_monitored is not None and tbl_low not in dynamic_monitored:
                continue
            if not st.enabled and not force_all:
                continue
            eff_interval = dynamic_monitored.get(tbl_low, st.interval_sec) if dynamic_monitored else st.interval_sec
            if not force_all and (now - st.last_scan_ts) < eff_interval:
                continue

            try:
                spec = resolve_dynamic_table_spec(conn, self.settings.db_source_schema, st.table_name)
            except Exception as exc:
                self.logger.warning(f"Omitiendo {st.table_name}: {exc}")
                continue

            summary["checked"] += 1
            checksum = self._get_table_checksum(conn, spec.name)

            # Primer arranque: baseline silencioso (no sobrescribe sucursales)
            if not st.baseline_done:
                rows_map = self._fetch_table_hashes(conn, spec)
                count = self.store.save_baseline(spec.name, checksum, rows_map)
                summary["baselines_created"] += 1
                self.logger.info(
                    f"[BASELINE] {spec.name}: {count} registros capturados en SQLite (checksum={checksum})"
                )
                continue

            # Compuerta rápida: si checksum coincide y no es escaneo forzado, salir al instante
            if not force_all and checksum is not None and checksum == st.last_checksum:
                self.store.touch_scan_ts(spec.name)
                continue

            # Checksum cambió (o no disponible): comparar hashes de filas contra SQLite
            rows_map = self._fetch_table_hashes(conn, spec)
            diff = self.store.compute_diff_and_update(spec.name, checksum, rows_map)
            if diff.total_changes > 0:
                summary["changed_tables"] += 1
                summary["enqueued_i"] += len(diff.inserts)
                summary["enqueued_u"] += len(diff.updates)
                summary["quarantined_d"] += len(diff.deletes)
                self._enqueue_events(
                    conn, spec, diff.inserts, diff.updates, diff.deletes,
                    delete_policy=st.delete_policy,
                )
                self.logger.info(
                    f"[DETECTADO] {spec.name}: CHECKSUM {st.last_checksum} -> {checksum} | "
                    f"+{len(diff.inserts)} I, ~{len(diff.updates)} U, -{len(diff.deletes)} D (politica={st.delete_policy})"
                )

        return summary

    def maybe_run_deep_audit(self, auto_heal_override: Optional[bool] = None) -> bool:
        """Ejecuta auditoría profunda / auto-sanación periódica según configuración."""
        interval = max(60, int(self.settings.deep_audit_interval_sec))
        now = time.time()
        if (now - self._last_deep_audit_ts) < interval:
            return False

        self._last_deep_audit_ts = now
        auto_heal = (
            self.settings.auto_heal_enabled
            if auto_heal_override is None
            else auto_heal_override
        )
        apply_fixes = auto_heal and (not self.settings.dry_run)
        self.logger.info(
            f"[AUDITORIA PROFUNDA] Iniciando verificación de drift (auto_heal={apply_fixes})..."
        )
        reports = run_drift_check(
            self.settings,
            branch_codes=self.settings.allowed_branches or None,
            apply_fixes=apply_fixes,
        )
        drifts = sum(1 for r in reports if r.has_drift)
        fixed = sum(r.reconciliados for r in reports)
        self.logger.info(
            f"[AUDITORIA PROFUNDA] Finalizada: {len(reports)} evaluaciones, {drifts} con drift, {fixed} auto-sanados."
        )
        return True
