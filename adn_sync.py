#!/usr/bin/env python3
"""
Punto de entrada unificado de adn-replication (compatible con PyInstaller .exe).

Ejemplos:
  ADNReplication.exe                   -> Abre la GUI moderna de control
  ADNReplication.exe --worker          -> Ejecuta el worker en consola
  ADNReplication.exe --dry-run         -> Ejecuta un ciclo dry-run sin escribir en sucursales
  ADNReplication.exe --service         -> Host de servicio de Windows (llamado por SCM)
  ADNReplication.exe --install-service -> Instala el servicio de Windows (Admin)
  ADNReplication.exe --start-service   -> Inicia el servicio de Windows
  ADNReplication.exe --stop-service    -> Detiene el servicio de Windows
  ADNReplication.exe --remove-service  -> Desinstala el servicio de Windows
  ADNReplication.exe --reconcile       -> Verifica drift (dry-run por defecto)
"""
from __future__ import annotations

import argparse
import signal
import sys
import threading

from worker.bootstrap_db import ensure_control_tables
from worker.config import load_settings
from worker.logger import setup_logging
from worker.reconcile import run_drift_check
from worker.windows_service import (
    install_service,
    query_service_status,
    remove_service,
    run_windows_service_host,
    start_service,
    stop_service,
)
from worker.worker_sync import ReplicationWorker


def main() -> int:
    parser = argparse.ArgumentParser(description="ADN Replication Control Center")
    parser.add_argument("--worker", action="store_true", help="Ejecutar worker persistente en consola")
    parser.add_argument("--no-autonomous", action="store_true", help="Desactivar detección autónoma sin triggers")
    parser.add_argument("--dry-run", action="store_true", help="Simular sin escribir en sucursales")
    parser.add_argument("--once", action="store_true", help="Ejecutar un solo ciclo del worker")
    parser.add_argument("--service", action="store_true", help="Ejecutar como Servicio de Windows (SCM)")
    parser.add_argument("--install-service", action="store_true", help="Instalar servicio de Windows")
    parser.add_argument("--remove-service", action="store_true", help="Desinstalar servicio de Windows")
    parser.add_argument("--start-service", action="store_true", help="Iniciar servicio de Windows")
    parser.add_argument("--stop-service", action="store_true", help="Detener servicio de Windows")
    parser.add_argument("--service-status", action="store_true", help="Consultar estado del servicio")
    parser.add_argument("--init-db", action="store_true", help="Crear/verificar tablas de control en MariaDB")
    parser.add_argument("--reconcile", action="store_true", help="Verificar drift entre ADN y sucursales")
    parser.add_argument("--apply", action="store_true", help="Aplicar correcciones en --reconcile")
    parser.add_argument("--branches", default="", help="Filtrar sucursales (coma)")
    parser.add_argument("--tables", default="", help="Filtrar tablas (coma)")
    args = parser.parse_args()

    settings = load_settings()
    if args.dry_run:
        settings.dry_run = True
    if args.no_autonomous:
        settings.autonomous_mode = False

    if args.service:
        run_windows_service_host()
        return 0

    if args.service_status:
        print(query_service_status(settings.service_name))
        return 0

    if args.install_service:
        ok, out = install_service(settings.service_name, settings.service_display_name)
        print(out)
        return 0 if ok else 1

    if args.init_db:
        ok, msg, status_map = ensure_control_tables(settings)
        print(msg)
        for name, exists in status_map.items():
            print(f"  [{'OK' if exists else 'FALTA'}] {name}")
        return 0 if ok else 1

    if args.remove_service:
        ok, out = remove_service(settings.service_name)
        print(out)
        return 0 if ok else 1

    if args.start_service:
        ok, out = start_service(settings.service_name)
        print(out)
        return 0 if ok else 1

    if args.stop_service:
        ok, out = stop_service(settings.service_name)
        print(out)
        return 0 if ok else 1

    if args.reconcile:
        branches = [b.strip() for b in args.branches.split(",") if b.strip()] or None
        tables = [t.strip() for t in args.tables.split(",") if t.strip()] or None
        reports = run_drift_check(settings, branch_codes=branches, table_names=tables, apply_fixes=args.apply)
        for r in reports:
            print(
                f"{r.suc_codigo:8s} | {r.tabla:18s} | orig={r.conteo_origen} dest={r.conteo_destino} "
                f"falt={r.faltantes_destino} extra={r.extra_destino} hash_diff={r.diferencias_hash} fix={r.reconciliados}"
            )
        return 0

    if args.worker or args.dry_run or args.once:
        logger = setup_logging(settings)
        stop_ev = threading.Event()
        worker = ReplicationWorker(settings, logger=logger, stop_event=stop_ev)

        def _handle_sig(*_: object) -> None:
            stop_ev.set()

        signal.signal(signal.SIGINT, _handle_sig)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _handle_sig)

        if args.once:
            res = worker.run_once()
            print(res)
            worker.close()
            return 0

        worker.run_forever()
        return 0

    # Modo por defecto: GUI moderna
    from gui.app import launch_gui

    launch_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
