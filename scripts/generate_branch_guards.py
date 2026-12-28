#!/usr/bin/env python3
"""
Genera triggers defensivos (guards) para proteger las 12 tablas maestras
en una base operativa destino (ej. adn001, adn002).

Los triggers bloquean INSERT/UPDATE/DELETE manuales con SIGNAL SQLSTATE '45000'
a menos que la sesión tenga `SET @ADN_SYNC_BYPASS = 1;` (usado por el worker).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from worker.metadata import MASTER_TABLES  # noqa: E402


def render_branch_guards(branch_schema: str) -> str:
    lines: List[str] = [
        "-- ============================================================================",
        f"-- adn-replication - Guards de protección para sucursal `{branch_schema}`",
        "-- Impide modificaciones manuales locales sobre tablas maestras replicadas.",
        "-- El worker establece @ADN_SYNC_BYPASS = 1 en su sesión dedicada.",
        "-- ============================================================================",
        "",
        f"USE `{branch_schema}`;",
        "",
        "DELIMITER $$",
        "",
    ]

    for spec in MASTER_TABLES:
        tbl = spec.name
        lines.extend([
            f"-- Protección para {tbl}",
            f"DROP TRIGGER IF EXISTS `trg_guard_bi_{tbl}`$$",
            f"CREATE TRIGGER `trg_guard_bi_{tbl}`",
            f"BEFORE INSERT ON `{tbl}`",
            "FOR EACH ROW",
            "BEGIN",
            "  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN",
            "    SIGNAL SQLSTATE '45000'",
            f"      SET MESSAGE_TEXT = 'Bloqueado: {tbl} es maestro replicado desde ADN (INSERT no permitido).';",
            "  END IF;",
            "END$$",
            "",
            f"DROP TRIGGER IF EXISTS `trg_guard_bu_{tbl}`$$",
            f"CREATE TRIGGER `trg_guard_bu_{tbl}`",
            f"BEFORE UPDATE ON `{tbl}`",
            "FOR EACH ROW",
            "BEGIN",
            "  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN",
            "    SIGNAL SQLSTATE '45000'",
            f"      SET MESSAGE_TEXT = 'Bloqueado: {tbl} es maestro replicado desde ADN (UPDATE no permitido).';",
            "  END IF;",
            "END$$",
            "",
            f"DROP TRIGGER IF EXISTS `trg_guard_bd_{tbl}`$$",
            f"CREATE TRIGGER `trg_guard_bd_{tbl}`",
            f"BEFORE DELETE ON `{tbl}`",
            "FOR EACH ROW",
            "BEGIN",
            "  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN",
            "    SIGNAL SQLSTATE '45000'",
            f"      SET MESSAGE_TEXT = 'Bloqueado: {tbl} es maestro replicado desde ADN (DELETE no permitido).';",
            "  END IF;",
            "END$$",
            "",
        ])

    lines.extend(["DELIMITER ;", ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera triggers defensivos para una sucursal ADNxxx."
    )
    parser.add_argument("branch_schema", help="Nombre del esquema destino (ej. adn001)")
    parser.add_argument("-o", "--output", default="", help="Archivo SQL de salida")
    args = parser.parse_args()

    out_path = (
        Path(args.output)
        if args.output
        else ROOT / "sql" / f"generated/guards_{args.branch_schema.lower()}.sql"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_branch_guards(args.branch_schema), encoding="utf-8")
    print(f"[OK] Guards generados en {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
