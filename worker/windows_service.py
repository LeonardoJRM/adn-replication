"""
Integración nativa con Windows Service Manager (pywin32).
Permite que el mismo ejecutable .exe funcione como servicio de Windows
y pueda ser instalado, iniciado, detenido o consultado desde la GUI o CLI.
"""
from __future__ import annotations

import subprocess
import sys
import threading
from typing import Tuple

from worker.config import get_app_base_dir, load_settings
from worker.logger import setup_logging
from worker.worker_sync import ReplicationWorker

SERVICE_NAME = "ADNReplicationService"
SERVICE_DISPLAY_NAME = "ADN Replication Sync Service"
SERVICE_DESCRIPTION = (
    "Servicio de replicación maestro -> sucursales para catálogos ADN en MariaDB."
)


def query_service_status(service_name: str = SERVICE_NAME) -> str:
    """Retorna RUNNING, STOPPED, PAUSED, NOT_INSTALLED o UNKNOWN."""
    if sys.platform != "win32":
        return "UNSUPPORTED_OS"
    try:
        res = subprocess.run(
            ["sc", "query", service_name],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout + "\n" + res.stderr).upper()
        if "1060" in out or "DOES NOT EXIST" in out or "NO EXISTE" in out:
            return "NOT_INSTALLED"
        if "RUNNING" in out:
            return "RUNNING"
        if "STOPPED" in out:
            return "STOPPED"
        if "PAUSED" in out:
            return "PAUSED"
        if "START_PENDING" in out:
            return "START_PENDING"
        if "STOP_PENDING" in out:
            return "STOP_PENDING"
        return "UNKNOWN"
    except Exception:
        return "UNKNOWN"


def _run_sc(args: list[str]) -> Tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Solo soportado en Windows."
    try:
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = (res.stdout + "\n" + res.stderr).strip()
        return res.returncode == 0, output
    except Exception as exc:
        return False, str(exc)


def install_service(
    service_name: str = SERVICE_NAME,
    display_name: str = SERVICE_DISPLAY_NAME,
) -> Tuple[bool, str]:
    """Registra el servicio usando sc.exe (requiere consola elevada/Administrador)."""
    if getattr(sys, "frozen", False):
        bin_path = f'"{sys.executable}" --service'
    else:
        script = get_app_base_dir() / "adn_sync.py"
        bin_path = f'"{sys.executable}" "{script}" --service'

    # IMPORTANTE: en Windows sc.exe exige cada opción 'clave=' y su valor
    # como argumentos separados para que subprocess no los envuelva entre comillas.
    ok, out = _run_sc(
        [
            "sc",
            "create",
            service_name,
            "binPath=",
            bin_path,
            "start=",
            "auto",
            "DisplayName=",
            display_name,
        ]
    )
    if ok:
        _run_sc(["sc", "description", service_name, SERVICE_DESCRIPTION])
    return ok, out


def remove_service(service_name: str = SERVICE_NAME) -> Tuple[bool, str]:
    _run_sc(["sc", "stop", service_name])
    return _run_sc(["sc", "delete", service_name])


def start_service(service_name: str = SERVICE_NAME) -> Tuple[bool, str]:
    return _run_sc(["sc", "start", service_name])


def stop_service(service_name: str = SERVICE_NAME) -> Tuple[bool, str]:
    return _run_sc(["sc", "stop", service_name])


def run_windows_service_host() -> None:
    """Punto de entrada real cuando Windows SCM inicia el servicio."""
    if sys.platform != "win32":
        raise RuntimeError("El host de servicio de Windows solo funciona en Windows.")

    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class ADNReplicationWinService(win32serviceutil.ServiceFramework):
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY_NAME
        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args: list[str]) -> None:
            super().__init__(args)
            self.hWaitStop = win32event.CreateEvent(None, 0, 0, None)
            self.stop_event = threading.Event()
            self.worker_thread: threading.Thread | None = None

        def SvcStop(self) -> None:
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.stop_event.set()
            win32event.SetEvent(self.hWaitStop)

        def SvcDoRun(self) -> None:
            servicemanager.LogMsg(
                servicemanager.EVENTLOG_INFORMATION_TYPE,
                servicemanager.PYS_SERVICE_STARTED,
                (self._svc_name_, ""),
            )
            settings = load_settings()
            logger = setup_logging(settings, log_filename="adn_service.log")
            worker = ReplicationWorker(settings, logger=logger, stop_event=self.stop_event)

            self.worker_thread = threading.Thread(target=worker.run_forever, daemon=True)
            self.worker_thread.start()

            win32event.WaitForSingleObject(self.hWaitStop, win32event.INFINITE)
            if self.worker_thread is not None:
                self.worker_thread.join(timeout=10)

            servicemanager.LogMsg(
                servicemanager.EVENTLOG_INFORMATION_TYPE,
                servicemanager.PYS_SERVICE_STOPPED,
                (self._svc_name_, ""),
            )

    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(ADNReplicationWinService)
    servicemanager.StartServiceCtrlDispatcher()
