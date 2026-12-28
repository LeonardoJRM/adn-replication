#!/usr/bin/env python3
"""
Script CLI de verificación de drift y reconciliación por lotes.

Por defecto ejecuta en modo seguro (dry-run): solo reporta y guarda en adn_sync_drift_log.
Uso:
  python scripts/reconcile.py --branches ADN001,ADN002
  python scripts/reconcile.py --branches ADN001 --tables adn_marcas,adn_productos --apply
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from worker.config import load_settings  # noqa: E402
from worker.reconcile import run_drift_check  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Drift check y reconciliación adn-replication")
    parser.add_argument("--branches", default="", help="Sucursales separadas por coma (vacío=todas)")
    parser.add_argument("--tables", default="", help="Tablas separadas por coma (vacío=12 maestras)")
    parser.add_argument("--apply", action="store_true", help="Aplicar correcciones en destino")
    args = parser.parse_args()

    settings = load_settings()
    branches = [b.strip() for b in args.branches.split(",") if b.strip()] or None
    tables = [t.strip() for t in args.tables.split(",") if t.strip()] or None

    reports = run_drift_check(
        settings,
        branch_codes=branches,
        table_names=tables,
        apply_fixes=args.apply,
    )

    drift_found = False
    print(
        f"{'SUCURSAL':8s} | {'TABLA':18s} | {'ORIG':>7s} | {'DEST':>7s} | "
        f"{'FALT':>5s} | {'EXTRA':>5s} | {'HASH':>5s} | {'FIX':>5s}"
    )
    print("-" * 82)
    for r in reports:
        if r.has_drift:
            drift_found = True
        print(
            f"{r.suc_codigo:8s} | {r.tabla:18s} | {r.conteo_origen:7d} | {r.conteo_destino:7d} | "
            f"{r.faltantes_destino:5d} | {r.extra_destino:5d} | {r.diferencias_hash:5d} | {r.reconciliados:5d}"
        )

    return 2 if (drift_found and not args.apply) else 0


if __name__ == "__main__":
    raise SystemExit(main())
