#!/usr/bin/env python3
"""
Generador idempotente de triggers para MariaDB 10.3.23 (esquema maestro `adn`).

Modos:
  - Por defecto (offline): usa `worker.metadata.MASTER_TABLES` (con los PKs reales
    ya verificados en MariaDB 10.3.23) y genera un archivo SQL listo para ejecutar.
  - Con `--include-update`: incluye triggers AFTER UPDATE.
  - Con `--include-delete`: incluye triggers AFTER DELETE (solo cuarentena en
    `adn_sync_delete_audit` + evento `D` en `adn_sync_outbox`; nunca borra en sucursales).
  - Con `--tables`: filtra un subconjunto de tablas para pruebas controladas.

Uso:
  python scripts/generate_triggers.py
  python scripts/generate_triggers.py --include-update --include-delete
  python scripts/generate_triggers.py --tables adn_marcas,adn_productos -o sql/generated/triggers_pilot.sql
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from worker.metadata import MASTER_TABLES, TableSpec  # noqa: E402


def _json_pk_expr(pk_cols: List[str], row_alias: str) -> str:
    pairs = ", ".join(f"'{col}', {row_alias}.`{col}`" for col in pk_cols)
    return f"JSON_OBJECT({pairs})"


def render_triggers_sql(
    tables: Iterable[TableSpec],
    source_schema: str = "adn",
    include_update: bool = False,
    include_delete: bool = True,
) -> str:
    lines: List[str] = [
        "-- ============================================================================",
        "-- adn-replication - Triggers generados automáticamente (MariaDB 10.3.23)",
        f"-- Esquema origen: {source_schema}",
        f"-- AFTER INSERT: SI | AFTER UPDATE: {'SI' if include_update else 'NO'} | AFTER DELETE (cuarentena): {'SI' if include_delete else 'NO'}",
        "-- Script idempotente (DROP TRIGGER IF EXISTS).",
        "-- Los triggers NO bloquean el maestro con conexiones a sucursales: solo",
        "-- encolan un evento liviano en adn_sync_outbox.",
        "-- ============================================================================",
        "",
        f"USE `{source_schema}`;",
        "",
        "DELIMITER $$",
        "",
    ]

    for spec in tables:
        tbl = spec.name
        pk_new = _json_pk_expr(spec.pk_columns, "NEW")
        pk_old = _json_pk_expr(spec.pk_columns, "OLD")

        lines.append(f"-- ----------------------------------------------------------------------------")
        lines.append(f"-- Tabla: {tbl} (orden={spec.order}, PK={spec.pk_columns})")
        if spec.notes:
            lines.append(f"-- Nota: {spec.notes}")
        if not spec.has_natural_key:
            lines.append(
                "-- [ATENCIÓN] Tabla sin clave natural única confirmada: revise PK_MAP antes de producción."
            )
        lines.append(f"-- ----------------------------------------------------------------------------")

        # AFTER INSERT
        trg_ai = f"trg_sync_ai_{tbl}"
        lines.extend([
            f"DROP TRIGGER IF EXISTS `{trg_ai}`$$",
            f"CREATE TRIGGER `{trg_ai}`",
            f"AFTER INSERT ON `{tbl}`",
            "FOR EACH ROW",
            "BEGIN",
            "  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN",
            "    INSERT INTO `adn_sync_outbox`",
            "      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)",
            "    VALUES",
            f"      ('{tbl}', 'I', {pk_new}, {spec.order}, USER(), 'PENDIENTE');",
            "  END IF;",
            "END$$",
            "",
        ])

        # AFTER UPDATE
        if include_update:
            trg_au = f"trg_sync_au_{tbl}"
            lines.extend([
                f"DROP TRIGGER IF EXISTS `{trg_au}`$$",
                f"CREATE TRIGGER `{trg_au}`",
                f"AFTER UPDATE ON `{tbl}`",
                "FOR EACH ROW",
                "BEGIN",
                "  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN",
                "    INSERT INTO `adn_sync_outbox`",
                "      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)",
                "    VALUES",
                f"      ('{tbl}', 'U', {pk_new}, {spec.order}, USER(), 'PENDIENTE');",
                "  END IF;",
                "END$$",
                "",
            ])

        # AFTER DELETE (solo cuarentena / auditoría, nunca borrado ciego en sucursales)
        if include_delete:
            trg_ad = f"trg_sync_ad_{tbl}"
            lines.extend([
                f"DROP TRIGGER IF EXISTS `{trg_ad}`$$",
                f"CREATE TRIGGER `{trg_ad}`",
                f"AFTER DELETE ON `{tbl}`",
                "FOR EACH ROW",
                "BEGIN",
                "  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN",
                "    INSERT INTO `adn_sync_outbox`",
                "      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)",
                "    VALUES",
                f"      ('{tbl}', 'D', {pk_old}, {spec.order}, USER(), 'CUARENTENA');",
                "",
                "    INSERT INTO `adn_sync_delete_audit`",
                "      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)",
                "    VALUES",
                f"      (LAST_INSERT_ID(), '{tbl}', {pk_old}, USER(), 'PENDIENTE');",
                "  END IF;",
                "END$$",
                "",
            ])

    lines.extend([
        "DELIMITER ;",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera triggers SQL idempotentes para adn-replication (MariaDB 10.3)."
    )
    parser.add_argument("--schema", default="adn", help="Esquema maestro (default: adn)")
    parser.add_argument(
        "--include-update",
        action="store_true",
        help="Generar triggers AFTER UPDATE además de AFTER INSERT",
    )
    parser.add_argument(
        "--no-delete-audit",
        action="store_true",
        help="Omitir triggers AFTER DELETE (cuarentena)",
    )
    parser.add_argument(
        "--tables",
        default="",
        help="Lista separada por comas para generar solo algunas tablas",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="sql/02_triggers_master.sql",
        help="Ruta del archivo SQL de salida",
    )
    args = parser.parse_args()

    selected = list(MASTER_TABLES)
    if args.tables.strip():
        wanted = {t.strip().lower() for t in args.tables.split(",") if t.strip()}
        selected = [t for t in MASTER_TABLES if t.name.lower() in wanted]
        if not selected:
            print(f"[ERROR] Ninguna tabla válida en --tables: {args.tables}", file=sys.stderr)
            return 1

    sql = render_triggers_sql(
        selected,
        source_schema=args.schema,
        include_update=args.include_update,
        include_delete=not args.no_delete_audit,
    )

    out_path = Path(args.output)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(sql, encoding="utf-8")
    print(f"[OK] Triggers generados en {out_path} ({len(selected)} tablas).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
