"""
Monitoreo en vivo de usuarios conectados, procesos activos y métricas
básicas de rendimiento en MariaDB 10.3 (sin alterar esquemas).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from worker.config import Settings
from worker.db import connect_mariadb


@dataclass
class ProcessEntry:
    pid: int
    user: str
    host: str
    db: str
    command: str
    time_sec: int
    state: str
    info: str


@dataclass
class UserSummary:
    user: str
    db: str
    connections: int
    active_queries: int
    max_time_sec: int


@dataclass
class DBMonitorSnapshot:
    unique_users: int = 0
    threads_connected: int = 0
    threads_running: int = 0
    max_connections: int = 0
    max_used_connections: int = 0
    slow_queries: int = 0
    uptime_sec: int = 0
    questions: int = 0
    processes: List[ProcessEntry] = field(default_factory=list)
    users_summary: List[UserSummary] = field(default_factory=list)


def format_uptime(seconds: int) -> str:
    days, rem = divmod(max(0, seconds), 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def fetch_db_monitor_snapshot(settings: Settings) -> DBMonitorSnapshot:
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=True)
    snap = DBMonitorSnapshot()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SHOW GLOBAL STATUS WHERE Variable_name IN (
                  'Threads_connected', 'Threads_running',
                  'Max_used_connections', 'Slow_queries',
                  'Uptime', 'Questions'
                )
                """
            )
            status_map = {r["Variable_name"]: int(r["Value"] or 0) for r in cur.fetchall()}

            cur.execute("SHOW GLOBAL VARIABLES LIKE 'max_connections'")
            var_row = cur.fetchone()
            snap.max_connections = int(var_row["Value"] or 0) if var_row else 0

            snap.threads_connected = status_map.get("Threads_connected", 0)
            snap.threads_running = status_map.get("Threads_running", 0)
            snap.max_used_connections = status_map.get("Max_used_connections", 0)
            snap.slow_queries = status_map.get("Slow_queries", 0)
            snap.uptime_sec = status_map.get("Uptime", 0)
            snap.questions = status_map.get("Questions", 0)

            cur.execute("SHOW FULL PROCESSLIST")
            proc_rows = cur.fetchall()

        unique_users = set()
        grouped: Dict[Tuple[str, str], List[int]] = {}
        processes: List[ProcessEntry] = []

        for r in proc_rows:
            user = str(r.get("User") or "")
            host = str(r.get("Host") or "")
            db = str(r.get("db") or "-")
            cmd = str(r.get("Command") or "")
            t_sec = int(r.get("Time") or 0)
            state = str(r.get("State") or "")
            info = str(r.get("Info") or "")

            processes.append(
                ProcessEntry(
                    pid=int(r.get("Id") or 0),
                    user=user,
                    host=host,
                    db=db,
                    command=cmd,
                    time_sec=t_sec,
                    state=state,
                    info=info,
                )
            )
            if user.lower() != "system user":
                unique_users.add(user)
            key = (user, db)
            agg = grouped.setdefault(key, [0, 0, 0])
            agg[0] += 1
            if cmd != "Sleep":
                agg[1] += 1
            if t_sec > agg[2]:
                agg[2] = t_sec

        processes.sort(key=lambda p: (0 if p.command != "Sleep" else 1, -p.time_sec))
        summary = [
            UserSummary(
                user=user,
                db=db,
                connections=vals[0],
                active_queries=vals[1],
                max_time_sec=vals[2],
            )
            for (user, db), vals in grouped.items()
        ]
        summary.sort(key=lambda u: (-u.active_queries, -u.connections, u.user))

        snap.unique_users = len(unique_users)
        snap.processes = processes
        snap.users_summary = summary
        return snap
    finally:
        conn.close()


def kill_db_process(settings: Settings, pid: int) -> None:
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(f"KILL {int(pid)}")
    finally:
        conn.close()
