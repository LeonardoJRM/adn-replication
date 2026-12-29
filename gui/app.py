"""
Dashboard desktop moderno (Dark Mode tecnológico) para adn-replication.
Construido con CustomTkinter; se compila en un único .exe junto al worker y servicio.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Dict, List, Optional

import customtkinter as ctk
from PIL import Image

from worker.bootstrap_db import ensure_control_tables
from worker.branch_tables import (
    get_branch_table_summary,
    get_branch_tables,
    save_branch_tables,
)
from worker.config import Settings, get_app_base_dir, load_settings, save_settings
from worker.db import connect_mariadb
from worker.db_monitor import (
    fetch_db_monitor_snapshot,
    format_uptime,
    kill_db_process,
)
from worker.doccli_sync import (
    DEFAULT_COMMENT_FORMULA,
    combine_dev_orig_dest,
    delete_doccli_rule,
    list_doccli_rules,
    list_tipodoc_codes,
    list_tipodoc_entries,
    preview_formula,
    save_doccli_rules_batch,
    split_dev_orig_dest,
    sync_doccli_rules,
    toggle_doccli_rule,
)
from worker.fk_resolver import discover_fk_dependencies_detail, list_schema_tables
from worker.logger import clear_memory_logs, get_recent_logs, read_service_log_tail, setup_logging
from worker.metadata import MASTER_TABLES
from worker.reconcile import list_available_schemas, run_drift_check, run_forced_ab_sync
from worker import __version__
from worker.routing import format_duration_short, parse_duration_seconds
from worker.snapshot_store import SnapshotStore
from worker.updater import (
    UpdateInfo,
    check_for_updates,
    download_update_asset,
    launch_downloaded_installer,
)
from worker.windows_service import (
    install_service,
    query_service_status,
    remove_service,
    start_service,
    stop_service,
)
from worker.worker_sync import ReplicationWorker


def _resolve_asset(filename: str) -> Path:
    """Resuelve rutas de assets tanto en código fuente como en PyInstaller --onefile."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "assets" / filename
        if candidate.exists():
            return candidate
    return get_app_base_dir() / "assets" / filename

# Paleta moderna tecnológica (slate oscuro + cyan/emerald acentos)
BG_DARK = "#0B1120"
BG_PANEL = "#111827"
BG_CARD = "#1A2436"
BORDER_SUBTLE = "#293548"
INPUT_BG = "#0F172A"
ACCENT = "#06B6D4"
ACCENT_HOVER = "#0891B2"
SUCCESS = "#10B981"
WARNING = "#F59E0B"
DANGER = "#EF4444"
TEXT_MUTED = "#94A3B8"
TEXT_LIGHT = "#F1F5F9"


class ADNReplicationApp(ctk.CTk):
    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.settings = settings or load_settings()
        self.logger = setup_logging(self.settings)
        self.snapshot_store = SnapshotStore(self.settings.snapshot_db_path)

        self.title("ADN Replication Control Center — Modo Autónomo")
        self.geometry("1260x800")
        self.minsize(1060, 680)
        self.configure(fg_color=BG_DARK)
        self._apply_window_icon()

        # Estado de tareas largas (previene doble ejecución concurrente)
        self._task_running = False

        # Estado del worker embebido (para ejecución directa/pruebas desde GUI)
        self._embedded_stop = threading.Event()
        self._embedded_thread: Optional[threading.Thread] = None
        self._embedded_worker: Optional[ReplicationWorker] = None

        self._frames: Dict[str, ctk.CTkFrame] = {}
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._kpi_labels: Dict[str, ctk.CTkLabel] = {}

        self._configure_treeview_style()
        self._build_layout()
        self._show_view("dashboard")
        self._schedule_refresh()
        self._available_update: Optional[UpdateInfo] = None
        self.after(2500, lambda: self._check_updates_async(manual=False))

    def _configure_treeview_style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Tech.Treeview",
            background=BG_PANEL,
            foreground=TEXT_LIGHT,
            fieldbackground=BG_PANEL,
            rowheight=28,
            borderwidth=0,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Tech.Treeview.Heading",
            background=BG_CARD,
            foreground=ACCENT,
            font=("Segoe UI Semibold", 10),
            relief="flat",
        )
        style.map("Tech.Treeview", background=[("selected", "#155E75")])

    def _apply_window_icon(self) -> None:
        ico = _resolve_asset("adn_sync.ico")
        try:
            if ico.exists() and sys.platform == "win32":
                self.iconbitmap(default=str(ico))
        except Exception:
            pass

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)

        # Sidebar colapsable para mayor adaptabilidad visual
        self._sidebar_collapsed = False
        self._nav_labels: Dict[str, str] = {}
        self._dash_cards: List[ctk.CTkFrame] = []
        self._dash_cols = 0
        self._resize_after_id: Optional[str] = None

        sidebar = ctk.CTkFrame(self, width=236, corner_radius=0, fg_color=BG_PANEL)
        sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.pack_propagate(False)
        self.grid_columnconfigure(0, minsize=236, weight=0)
        self._sidebar = sidebar

        brand_row = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand_row.pack(pady=(18, 2), padx=14, fill="x")
        self._brand_row = brand_row

        self._logo_lbl = None
        png = _resolve_asset("adn_sync.png")
        if png.exists():
            try:
                pil_img = Image.open(png)
                self._logo_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(32, 32))
                self._logo_lbl = ctk.CTkLabel(brand_row, image=self._logo_img, text="")
                self._logo_lbl.pack(side="left", padx=(0, 8))
            except Exception:
                pass

        brand_txt = ctk.CTkFrame(brand_row, fg_color="transparent")
        brand_txt.pack(side="left", fill="x", expand=True)
        self._brand_txt = brand_txt
        ctk.CTkLabel(
            brand_txt,
            text="ADN // SYNC",
            font=ctk.CTkFont(family="Consolas", size=17, weight="bold"),
            text_color=ACCENT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            brand_txt,
            text=f"v{__version__} · Motor Autónomo",
            font=ctk.CTkFont(size=10),
            text_color=TEXT_MUTED,
        ).pack(anchor="w")

        self._sidebar_toggle = ctk.CTkButton(
            brand_row,
            text="≡",
            width=30,
            height=30,
            corner_radius=7,
            fg_color=BG_CARD,
            hover_color="#293548",
            text_color=TEXT_LIGHT,
            font=ctk.CTkFont(size=16, weight="bold"),
            command=self._toggle_sidebar,
        )
        self._sidebar_toggle.pack(side="right")

        div = ctk.CTkFrame(sidebar, height=1, fg_color=BORDER_SUBTLE)
        div.pack(fill="x", padx=14, pady=(14, 10))

        nav_items = [
            ("dashboard", "Dashboard", "⌂"),
            ("autonomy", "Cadencia y Tablas", "◷"),
            ("branches", "Sucursales", "◈"),
            ("ab_sync", "Replicación A → B", "⇄"),
            ("doccli", "Documentos / CXC", "◫"),
            ("queue", "Cola y Cuarentena", "▤"),
            ("reconcile", "Reconciliación / Drift", "✓"),
            ("monitor", "Monitor BD", "◉"),
            ("logs", "Logs en Vivo", "≡"),
            ("settings", "Servicio y Config", "⚙"),
        ]
        self._nav_icons: Dict[str, str] = {}
        for key, label, icon in nav_items:
            self._nav_labels[key] = label
            self._nav_icons[key] = icon
            btn = ctk.CTkButton(
                sidebar,
                text=f"  {icon}   {label}",
                height=38,
                anchor="w",
                corner_radius=8,
                fg_color="transparent",
                hover_color=BG_CARD,
                text_color=TEXT_LIGHT,
                font=ctk.CTkFont(size=13),
                command=lambda k=key: self._show_view(k),
            )
            btn.pack(fill="x", padx=12, pady=2)
            self._nav_buttons[key] = btn

        spacer = ctk.CTkFrame(sidebar, fg_color="transparent")
        spacer.pack(fill="both", expand=True)

        self._update_pill_btn = ctk.CTkButton(
            sidebar,
            text="↑ Actualización disponible",
            height=30,
            corner_radius=8,
            fg_color="#059669",
            hover_color="#047857",
            text_color="#FFFFFF",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._prompt_install_update,
        )
        # Se muestra solo cuando hay una versión más nueva en GitHub Releases

        self._sidebar_status = ctk.CTkLabel(
            sidebar,
            text="● Servicio: consultando...",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=TEXT_MUTED,
        )
        self._sidebar_status.pack(padx=16, pady=(0, 4), anchor="w")

        self._sidebar_footer = ctk.CTkLabel(
            sidebar,
            text="MariaDB 10.3 · Latin1",
            font=ctk.CTkFont(size=10),
            text_color="#64748B",
        )
        self._sidebar_footer.pack(padx=16, pady=(0, 14), anchor="w")

        # Main container
        self._main = ctk.CTkFrame(self, fg_color=BG_DARK, corner_radius=0)
        self._main.grid(row=0, column=1, sticky="nsew", padx=20, pady=(16, 10))
        self._main.grid_columnconfigure(0, weight=1)
        self._main.grid_rowconfigure(0, weight=1)

        self.bind("<Configure>", self._on_window_resize)

        # Barra global inferior de estado y progreso (siempre visible)
        status_strip = ctk.CTkFrame(
            self, height=34, corner_radius=0, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE
        )
        status_strip.grid(row=1, column=1, sticky="ew")
        status_strip.grid_columnconfigure(1, weight=1)

        self._global_status_lbl = ctk.CTkLabel(
            status_strip,
            text="● Listo — sin tareas en ejecución",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
        )
        self._global_status_lbl.grid(row=0, column=0, padx=14, pady=5, sticky="w")

        self._global_progress = ctk.CTkProgressBar(
            status_strip, width=220, height=10, progress_color=ACCENT, fg_color=INPUT_BG
        )
        self._global_progress.set(0)
        self._global_progress.grid(row=0, column=2, padx=(8, 8), pady=5, sticky="e")

        self._global_pct_lbl = ctk.CTkLabel(
            status_strip,
            text="0%",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color=ACCENT,
            width=42,
        )
        self._global_pct_lbl.grid(row=0, column=3, padx=(0, 14), pady=5, sticky="e")

        self._build_dashboard_view()
        self._build_autonomy_view()
        self._build_branches_view()
        self._build_ab_sync_view()
        self._build_doccli_view()
        self._build_queue_view()
        self._build_reconcile_view()
        self._build_monitor_view()
        self._build_logs_view()
        self._build_settings_view()

    def _set_progress(self, pct: float, message: str, color: str = ACCENT) -> None:
        """Actualiza barra global + barras de vista activa de forma segura en hilo UI."""
        clamped = max(0.0, min(1.0, pct))
        pct_text = f"{int(round(clamped * 100))}%"

        def _apply() -> None:
            self._global_progress.set(clamped)
            self._global_progress.configure(progress_color=color)
            self._global_pct_lbl.configure(text=pct_text, text_color=color)
            self._global_status_lbl.configure(text=f"● {message}", text_color=TEXT_LIGHT if clamped < 1.0 else color)

            if hasattr(self, "_drift_progress"):
                self._drift_progress.set(clamped)
                self._drift_progress.configure(progress_color=color)
                self._drift_pct_lbl.configure(text=pct_text, text_color=color)
                self._drift_status_lbl.configure(text=message)
            if hasattr(self, "_ab_progress"):
                self._ab_progress.set(clamped)
                self._ab_progress.configure(progress_color=color)
                self._ab_pct_lbl.configure(text=pct_text, text_color=color)
                self._ab_status_lbl.configure(text=message)
            if hasattr(self, "_doc_progress"):
                self._doc_progress.set(clamped)
                self._doc_progress.configure(progress_color=color)
                self._doc_pct_lbl.configure(text=pct_text, text_color=color)
                self._doc_status_lbl.configure(text=message)

        self.after(0, _apply)

    def _show_view(self, key: str) -> None:
        for k, frame in self._frames.items():
            frame.grid_forget()
        for k, btn in self._nav_buttons.items():
            btn.configure(fg_color=BG_CARD if k == key else "transparent")
        self._frames[key].grid(row=0, column=0, sticky="nsew")
        if key == "autonomy":
            self._refresh_autonomy()
        elif key == "branches":
            self._refresh_branches()
        elif key == "ab_sync":
            self._refresh_ab_schemas()
        elif key == "doccli":
            self._refresh_doccli_view()
        elif key == "queue":
            self._refresh_queue()
        elif key == "monitor":
            self._refresh_db_monitor()
        elif key == "logs":
            self._refresh_logs()

    def _toggle_sidebar(self) -> None:
        self._sidebar_collapsed = not self._sidebar_collapsed
        if self._sidebar_collapsed:
            self._brand_txt.pack_forget()
            if self._logo_lbl is not None:
                self._logo_lbl.pack_forget()
            self._sidebar_footer.pack_forget()
            self._sidebar_status.configure(text="●")
            self._sidebar_status.pack_configure(padx=0, anchor="center")
            self._sidebar_toggle.pack_configure(side="top", anchor="center")
            for k, btn in self._nav_buttons.items():
                btn.configure(text=self._nav_icons[k], anchor="center", width=44)
                btn.pack_configure(padx=10)
            self._sidebar.configure(width=68)
            self.grid_columnconfigure(0, minsize=68, weight=0)
        else:
            self._sidebar.configure(width=236)
            self.grid_columnconfigure(0, minsize=236, weight=0)
            self._sidebar_toggle.pack_configure(side="right", anchor="e")
            if self._logo_lbl is not None:
                self._logo_lbl.pack(side="left", padx=(0, 8), before=self._sidebar_toggle)
            self._brand_txt.pack(side="left", fill="x", expand=True, before=self._sidebar_toggle)
            self._sidebar_status.pack_configure(padx=16, anchor="w")
            self._sidebar_footer.pack(padx=16, pady=(0, 14), anchor="w")
            for k, btn in self._nav_buttons.items():
                btn.configure(text=f"  {self._nav_icons[k]}   {self._nav_labels[k]}", anchor="w", width=208)
                btn.pack_configure(padx=12)
            self._refresh_dashboard()
        self.update_idletasks()
        self._on_window_resize()

    def _on_window_resize(self, _evt: Any = None) -> None:
        if self._resize_after_id is not None:
            try:
                self.after_cancel(self._resize_after_id)
            except Exception:
                pass
        self._resize_after_id = self.after(90, self._reflow_responsive_grids)

    def _reflow_responsive_grids(self) -> None:
        self._resize_after_id = None
        if not hasattr(self, "_dash_grid") or not self._dash_cards:
            return
        width = max(400, self._main.winfo_width())
        if width >= 920:
            cols = 3
        elif width >= 580:
            cols = 2
        else:
            cols = 1

        if cols != self._dash_cols:
            self._dash_cols = cols
            for c in range(3):
                self._dash_grid.grid_columnconfigure(c, weight=1 if c < cols else 0)
            for idx, card in enumerate(self._dash_cards):
                r, c = divmod(idx, cols)
                card.grid_configure(row=r, column=c, sticky="ew", padx=6, pady=6)

        # Reflow adaptable también en Monitor BD (4 -> 2 -> 1 columnas)
        if hasattr(self, "_mon_grid") and getattr(self, "_mon_cards", None):
            if width >= 960:
                mcols = 4
            elif width >= 580:
                mcols = 2
            else:
                mcols = 1
            if mcols != getattr(self, "_mon_cols", 0):
                self._mon_cols = mcols
                for c in range(4):
                    self._mon_grid.grid_columnconfigure(c, weight=1 if c < mcols else 0)
                for idx, card in enumerate(self._mon_cards):
                    r, c = divmod(idx, mcols)
                    card.grid_configure(row=r, column=c, sticky="ew", padx=5, pady=5)

    # ------------------------------------------------------------------
    # Dashboard (Diseño fluido y adaptable)
    # ------------------------------------------------------------------
    def _build_dashboard_view(self) -> None:
        f = ctk.CTkScrollableFrame(self._main, fg_color="transparent")
        self._frames["dashboard"] = f
        f.grid_columnconfigure(0, weight=1)

        top_bar = ctk.CTkFrame(f, fg_color="transparent")
        top_bar.pack(fill="x", pady=(0, 10))

        title_col = ctk.CTkFrame(top_bar, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text="Panel de Control de Replicación",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=TEXT_LIGHT,
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Monitoreo en tiempo real desde el maestro hacia tus sucursales  ·  Eliminaciones (DELETE) protegidas en cuarentena",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
            wraplength=760,
            justify="left",
        ).pack(anchor="w", pady=(2, 0))

        badge_col = ctk.CTkFrame(top_bar, fg_color="transparent")
        badge_col.pack(side="right", anchor="n", pady=4)

        self._dash_conn_badge = ctk.CTkLabel(
            badge_col,
            text=f"DB: {self.settings.db_host}:{self.settings.db_port}/{self.settings.db_source_schema}",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            text_color=ACCENT,
            fg_color=BG_CARD,
            corner_radius=8,
            padx=12,
            pady=6,
        )
        self._dash_conn_badge.pack(side="right", padx=(8, 0))

        self._dash_dry_badge = ctk.CTkLabel(
            badge_col,
            text="MODO SIMULACIÓN (DRY-RUN)",
            font=ctk.CTkFont(family="Consolas", size=10, weight="bold"),
            text_color="#111827",
            fg_color=WARNING,
            corner_radius=8,
            padx=10,
            pady=6,
        )
        if self.settings.dry_run:
            self._dash_dry_badge.pack(side="right")

        grid = ctk.CTkFrame(f, fg_color="transparent")
        grid.pack(fill="x", pady=(0, 12))
        self._dash_grid = grid
        for i in range(3):
            grid.grid_columnconfigure(i, weight=1)

        cards = [
            ("service", "SERVICIO DE WINDOWS", "—", ACCENT, "Motor automático en segundo plano", lambda: self._show_view("settings")),
            ("embedded", "WORKER DE ESTA VENTANA", "DETENIDO", TEXT_MUTED, "Ejecución local para pruebas", None),
            ("branches_active", "SUCURSALES ACTIVAS", "0", SUCCESS, "Recibiendo cambios · clic para abrir", lambda: self._show_view("branches")),
            ("pending", "EVENTOS PENDIENTES", "0", WARNING, "En cola por aplicar · clic para indagar", lambda: self._open_kpi_drilldown("pending")),
            ("errors", "ERRORES ABIERTOS", "0", DANGER, "Con fallo o reintento · clic para indagar", lambda: self._open_kpi_drilldown("errors")),
            ("quarantine", "ELIMINACIONES EN CUARENTENA", "0", "#A855F7", "Bloqueadas por seguridad · clic para revisar", lambda: self._open_kpi_drilldown("quarantine")),
        ]
        self._dash_cards = []
        for idx, (key, title, initial, color, subtitle, on_click) in enumerate(cards):
            r, c = divmod(idx, 3)
            card = ctk.CTkFrame(
                grid,
                fg_color=BG_CARD,
                border_width=1,
                border_color=BORDER_SUBTLE,
                corner_radius=12,
            )
            card.grid(row=r, column=c, sticky="ew", padx=6, pady=6)

            # Línea de acento superior sutil
            stripe = ctk.CTkFrame(card, height=3, fg_color=color, corner_radius=2)
            stripe.pack(fill="x", padx=14, pady=(0, 10))

            lbl_title = ctk.CTkLabel(
                card, text=title, font=ctk.CTkFont(size=10, weight="bold"), text_color=TEXT_MUTED
            )
            lbl_title.pack(anchor="w", padx=16, pady=(2, 2))

            val = ctk.CTkLabel(
                card, text=initial, font=ctk.CTkFont(size=24, weight="bold"), text_color=color
            )
            val.pack(anchor="w", padx=16)

            lbl_sub = ctk.CTkLabel(
                card, text=subtitle, font=ctk.CTkFont(size=10), text_color="#64748B"
            )
            lbl_sub.pack(anchor="w", padx=16, pady=(2, 14))

            if on_click is not None:
                for widget in (card, stripe, lbl_title, val, lbl_sub):
                    widget.configure(cursor="hand2")
                    widget.bind("<Button-1>", lambda _e, fn=on_click: fn())
                card.bind(
                    "<Enter>",
                    lambda _e, crd=card, clr=color: crd.configure(border_color=clr, fg_color="#202D44"),
                )
                card.bind(
                    "<Leave>",
                    lambda _e, crd=card: crd.configure(border_color=BORDER_SUBTLE, fg_color=BG_CARD),
                )
            self._kpi_labels[key] = val
            self._dash_cards.append(card)
        self._dash_cols = 3

        # Quick controls & runtime flags
        actions = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        actions.pack(fill="x", padx=6, pady=6)

        act_hdr = ctk.CTkFrame(actions, fg_color="transparent")
        act_hdr.pack(fill="x", padx=16, pady=(14, 10))
        ctk.CTkLabel(
            act_hdr,
            text="Acciones rápidas",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=TEXT_LIGHT,
        ).pack(side="left")

        self._dash_meta = ctk.CTkLabel(
            act_hdr, text="", font=ctk.CTkFont(family="Consolas", size=11), text_color=TEXT_MUTED
        )
        self._dash_meta.pack(side="right")

        row = ctk.CTkFrame(actions, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 12))

        ctk.CTkButton(
            row, text="▶ Iniciar Worker Local", fg_color=SUCCESS, hover_color="#059669",
            command=self._start_embedded_worker, height=38, corner_radius=8,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            row, text="■ Detener Worker Local", fg_color=DANGER, hover_color="#DC2626",
            command=self._stop_embedded_worker, height=38, corner_radius=8,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            row, text="↻ Refrescar Ahora", fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self._refresh_dashboard, height=38, corner_radius=8,
        ).pack(side="left", padx=(0, 10))

        ctk.CTkButton(
            row, text="⚙ Configurar Conexión", fg_color=BG_CARD, hover_color="#293548",
            command=lambda: self._show_view("settings"), height=38, corner_radius=8,
        ).pack(side="left")

        flags_pill = ctk.CTkFrame(actions, fg_color=INPUT_BG, corner_radius=10)
        flags_pill.pack(fill="x", padx=16, pady=(0, 14))
        flags_row = ctk.CTkFrame(flags_pill, fg_color="transparent")
        flags_row.pack(fill="x", padx=14, pady=10)
        self._sw_sync_enabled = ctk.CTkSwitch(
            flags_row, text="Replicación global activa",
            progress_color=SUCCESS,
            command=lambda: self._push_db_flag("SYNC_ENABLED", self._sw_sync_enabled.get()),
        )
        self._sw_sync_enabled.pack(side="left", padx=(0, 22))
        self._sw_prop_update = ctk.CTkSwitch(
            flags_row, text="Propagar actualizaciones (UPDATE)",
            progress_color=ACCENT,
            command=lambda: self._push_db_flag("PROPAGAR_UPDATE", self._sw_prop_update.get()),
        )
        self._sw_prop_update.pack(side="left", padx=(0, 22))
        self._sw_auto_heal = ctk.CTkSwitch(
            flags_row, text="Auto-reparación periódica",
            progress_color="#A855F7",
            command=lambda: self._push_db_flag("AUTO_HEAL_ENABLED", self._sw_auto_heal.get()),
        )
        self._sw_auto_heal.pack(side="left", padx=(0, 22))
        self._sw_sincro_ext = ctk.CTkSwitch(
            flags_row, text="Sincronización Sucursales External",
            progress_color=WARNING,
            command=lambda: self._push_db_flag("SINCRO_EXTERNAL_ENABLED", self._sw_sincro_ext.get()),
        )
        self._sw_sincro_ext.pack(side="left")

        # Actividad reciente (hace que el Dashboard se sienta vivo y equilibrado)
        feed = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        feed.pack(fill="both", expand=True, padx=6, pady=(6, 4))

        feed_hdr = ctk.CTkFrame(feed, fg_color="transparent")
        feed_hdr.pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(
            feed_hdr, text="Actividad reciente",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT_LIGHT,
        ).pack(side="left")
        ctk.CTkButton(
            feed_hdr, text="Ver logs completos →", width=148, height=28,
            fg_color=BG_CARD, hover_color="#293548",
            command=lambda: self._show_view("logs"),
        ).pack(side="right")

        self._dash_feed_box = ctk.CTkTextbox(
            feed, height=130, fg_color="#060B16", text_color="#94A3B8",
            font=ctk.CTkFont(family="Consolas", size=11), wrap="word",
        )
        self._dash_feed_box.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self._dash_feed_box.insert("1.0", "Sin eventos recientes en esta sesión.")
        self._dash_feed_box.configure(state="disabled")

        self._dash_msg = ctk.CTkLabel(
            f, text="", font=ctk.CTkFont(size=12), text_color=TEXT_MUTED
        )
        self._dash_msg.pack(anchor="w", padx=8, pady=(2, 4))

    # ------------------------------------------------------------------
    # Autonomy (Triggerless CHECKSUM + SQLite Snapshot Cadence)
    # ------------------------------------------------------------------
    def _build_autonomy_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["autonomy"] = f

        ctk.CTkLabel(
            f, text="Evaluación Autónoma",
            font=ctk.CTkFont(size=24, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(0, 10))

        tbl_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        tbl_card.pack(fill="both", expand=True, pady=(0, 10))
        ctk.CTkFrame(tbl_card, height=3, fg_color=ACCENT, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        cols = ("tabla", "tier", "activo", "intervalo", "del_pol", "baseline", "filas", "checksum")
        self._auto_tree = ttk.Treeview(
            tbl_card, columns=cols, show="headings", style="Tech.Treeview", height=13, selectmode="extended"
        )
        for c, (t, w) in {
            "tabla": ("Tabla Maestra", 155),
            "tier": ("Nivel", 75),
            "activo": ("Activa", 60),
            "intervalo": ("Intervalo (s)", 85),
            "del_pol": ("Política DELETE", 120),
            "baseline": ("Baseline", 75),
            "filas": ("Filas SQLite", 85),
            "checksum": ("Último Checksum", 155),
        }.items():
            self._auto_tree.heading(c, text=t)
            self._auto_tree.column(c, width=w, anchor="w")
        self._auto_tree.bind("<<TreeviewSelect>>", self._update_auto_sel_label)
        self._auto_tree.bind("<Control-a>", self._select_all_auto_tables)
        self._auto_tree.bind("<Control-A>", self._select_all_auto_tables)
        self._auto_tree.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        ctrl_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        ctrl_card.pack(fill="x")

        bar = ctk.CTkFrame(ctrl_card, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=(12, 8))
        ctk.CTkLabel(bar, text="Tiempo sync:", text_color=TEXT_MUTED).pack(side="left", padx=(0, 6))
        self._auto_interval = ctk.CTkEntry(
            bar, width=78, placeholder_text="1m / 30s", fg_color=INPUT_BG, border_color=BORDER_SUBTLE
        )
        self._auto_interval.pack(side="left", padx=(0, 6))
        ctk.CTkButton(bar, text="Aplicar", width=70, fg_color=ACCENT, hover_color=ACCENT_HOVER, corner_radius=8,
                      command=self._apply_table_interval).pack(side="left", padx=(0, 6))
        for preset_lbl, preset_sec in (("5s", 5), ("30s", 30), ("1m", 60), ("5m", 300), ("15m", 900)):
            ctk.CTkButton(
                bar, text=preset_lbl, width=42, height=28, fg_color=BG_CARD, hover_color="#293548",
                corner_radius=7, command=lambda s=preset_sec: self._apply_preset_interval(s)
            ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(bar, text="Activar / Pausar", fg_color=WARNING, text_color="#111", corner_radius=8,
                      command=self._toggle_table_enabled).pack(side="left", padx=(8, 6))
        ctk.CTkButton(bar, text="Baseline", width=80, fg_color=DANGER, corner_radius=8,
                      command=self._reset_selected_baseline).pack(side="left", padx=(0, 6))
        ctk.CTkButton(bar, text="Crear / Verificar Tablas", fg_color=SUCCESS, hover_color="#059669", corner_radius=8,
                      command=self._create_control_tables).pack(side="left", padx=(0, 6))
        ctk.CTkButton(bar, text="↻", width=36, fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      command=self._refresh_autonomy).pack(side="left")

        del_pill = ctk.CTkFrame(ctrl_card, fg_color=INPUT_BG, corner_radius=10)
        del_pill.pack(fill="x", padx=14, pady=(0, 12))
        del_bar = ctk.CTkFrame(del_pill, fg_color="transparent")
        del_bar.pack(fill="x", padx=12, pady=8)
        ctk.CTkLabel(
            del_bar, text="Regla DELETE para tabla seleccionada:",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#C084FC"
        ).pack(side="left", padx=(0, 8))
        self._auto_del_policy = ctk.CTkOptionMenu(
            del_bar, values=["QUARANTINE", "ALLOW_DELETE", "IGNORE"],
            width=155, fg_color=BG_CARD, button_color="#293548", button_hover_color="#334155", height=30,
        )
        self._auto_del_policy.set("QUARANTINE")
        self._auto_del_policy.pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            del_bar, text="Aplicar regla DELETE", fg_color="#7C3AED", hover_color="#6D28D9",
            height=30, corner_radius=8, command=self._apply_table_delete_policy
        ).pack(side="left", padx=(0, 12))
        self._auto_sel_lbl = ctk.CTkLabel(
            del_bar, text="0 seleccionada(s) · Ctrl/Shift+Clic o Ctrl+A",
            font=ctk.CTkFont(size=11), text_color=TEXT_MUTED,
        )
        self._auto_sel_lbl.pack(side="right")

    def _select_all_auto_tables(self, _evt: Any = None) -> str:
        all_items = self._auto_tree.get_children()
        self._auto_tree.selection_set(all_items)
        self._update_auto_sel_label()
        return "break"

    def _update_auto_sel_label(self, _evt: Any = None) -> None:
        if hasattr(self, "_auto_sel_lbl"):
            n = len(self._auto_tree.selection())
            self._auto_sel_lbl.configure(
                text=f"{n} tabla(s) seleccionada(s) · Ctrl/Shift+Clic o Ctrl+A",
                text_color=ACCENT if n > 0 else TEXT_MUTED,
            )

    def _refresh_autonomy(self) -> None:
        prev_selected = set(self._selected_auto_tables()) if hasattr(self, "_auto_tree") else set()
        for i in self._auto_tree.get_children():
            self._auto_tree.delete(i)
        to_reselect = []
        for st in self.snapshot_store.get_all_table_states():
            iid = self._auto_tree.insert(
                "", "end",
                values=(
                    st.table_name,
                    st.tier,
                    "SI" if st.enabled else "NO",
                    format_duration_short(st.interval_sec),
                    st.delete_policy,
                    "LISTO" if st.baseline_done else "PENDIENTE",
                    st.row_count,
                    st.last_checksum or "-",
                ),
            )
            if st.table_name in prev_selected:
                to_reselect.append(iid)
        if to_reselect:
            self._auto_tree.selection_set(to_reselect)
        self._update_auto_sel_label()

    def _selected_auto_tables(self) -> List[str]:
        sel = self._auto_tree.selection()
        return [str(self._auto_tree.item(iid)["values"][0]) for iid in sel]

    def _selected_auto_table(self) -> Optional[str]:
        tables = self._selected_auto_tables()
        return tables[0] if tables else None

    def _apply_table_delete_policy(self) -> None:
        tables = self._selected_auto_tables()
        if not tables:
            messagebox.showinfo("Regla DELETE", "Selecciona una o más tablas en la lista (Ctrl/Shift+Clic o Ctrl+A).")
            return
        policy = self._auto_del_policy.get().strip().upper()
        if policy == "ALLOW_DELETE":
            preview = ", ".join(tables[:6]) + ("..." if len(tables) > 6 else "")
            ok = messagebox.askyesno(
                "Confirmar ALLOW_DELETE",
                f"Al activar ALLOW_DELETE en {len(tables)} tabla(s) ({preview}), cuando se elimine un registro "
                f"en el maestro ADN, el worker ejecutará DELETE físico en las sucursales.\n\n"
                f"Recuerda otorgar permiso DELETE en MariaDB para esas tablas si el usuario aún no lo tiene.\n\n"
                f"¿Deseas activar ALLOW_DELETE?",
            )
            if not ok:
                return
        for tbl in tables:
            self.snapshot_store.set_table_delete_policy(tbl, policy)
        self._refresh_autonomy()
        self._set_progress(1.0, f"Política DELETE '{policy}' aplicada a {len(tables)} tabla(s).", SUCCESS)

    def _apply_preset_interval(self, seconds: int) -> None:
        tables = self._selected_auto_tables()
        if not tables:
            messagebox.showinfo("Tiempo de sincronización", "Selecciona una o más tablas en la lista.")
            return
        for tbl in tables:
            self.snapshot_store.set_table_interval(tbl, seconds)
        self._refresh_autonomy()
        self._set_progress(1.0, f"Intervalo {format_duration_short(seconds)} aplicado a {len(tables)} tabla(s).", SUCCESS)

    def _apply_table_interval(self) -> None:
        tables = self._selected_auto_tables()
        if not tables:
            messagebox.showinfo("Tiempo de sincronización", "Selecciona una o más tablas en la lista.")
            return
        try:
            sec = parse_duration_seconds(self._auto_interval.get().strip())
        except ValueError as exc:
            messagebox.showwarning("Intervalo", str(exc))
            return
        for tbl in tables:
            self.snapshot_store.set_table_interval(tbl, sec)
        self._refresh_autonomy()
        self._set_progress(1.0, f"Intervalo {format_duration_short(sec)} aplicado a {len(tables)} tabla(s).", SUCCESS)

    def _toggle_table_enabled(self) -> None:
        tables = self._selected_auto_tables()
        if not tables:
            return
        for tbl in tables:
            st = self.snapshot_store.get_table_state(tbl)
            if st is not None:
                self.snapshot_store.set_table_enabled(tbl, not st.enabled)
        self._refresh_autonomy()
        self._set_progress(1.0, f"Estado alternado en {len(tables)} tabla(s).", SUCCESS)

    def _reset_selected_baseline(self) -> None:
        tables = self._selected_auto_tables()
        if not tables:
            return
        preview = ", ".join(tables[:6]) + ("..." if len(tables) > 6 else "")
        if messagebox.askyesno(
            "Recalcular Baseline",
            f"¿Reiniciar el baseline silencioso en SQLite para {len(tables)} tabla(s) ({preview})? "
            f"No borrará registros en sucursales.",
        ):
            for tbl in tables:
                self.snapshot_store.reset_baseline(tbl)
            self._refresh_autonomy()
            self._set_progress(1.0, f"Baseline reiniciado en {len(tables)} tabla(s).", WARNING)

    # ------------------------------------------------------------------
    # Branches
    # ------------------------------------------------------------------
    def _build_branches_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["branches"] = f

        ctk.CTkLabel(
            f, text="Catálogo Dinámico de Sucursales",
            font=ctk.CTkFont(size=24, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(0, 2))
        ctk.CTkLabel(
            f,
            text="Cada sucursal define sus propias tablas y herencia FK a replicar. Doble clic en una fila para configurar.",
            font=ctk.CTkFont(size=12), text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 10))

        tbl_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        tbl_card.pack(fill="both", expand=True, pady=(0, 10))
        ctk.CTkFrame(tbl_card, height=3, fg_color=SUCCESS, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        cols = ("suc", "schema", "tablas", "activo", "pausado", "piloto", "no_upd", "last_ok", "error")
        self._branches_tree = ttk.Treeview(tbl_card, columns=cols, show="headings", style="Tech.Treeview", height=14)
        headers = {
            "suc": ("Código", 85),
            "schema": ("Schema", 85),
            "tablas": ("Tablas / FK", 110),
            "activo": ("Activo", 60),
            "pausado": ("Pausado", 65),
            "piloto": ("Piloto", 60),
            "no_upd": ("Sin UPD", 65),
            "last_ok": ("Último OK", 95),
            "error": ("Último Error", 260),
        }
        for c, (text, w) in headers.items():
            self._branches_tree.heading(c, text=text)
            self._branches_tree.column(c, width=w, anchor="w")
        self._branches_tree.bind("<Double-1>", lambda _e: self._open_branch_tables_dialog())
        self._branches_tree.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        bar_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        bar_card.pack(fill="x")
        bar = ctk.CTkFrame(bar_card, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=12)
        ctk.CTkButton(
            bar, text="+ Nueva Sucursal", fg_color=SUCCESS, hover_color="#059669", corner_radius=8,
            command=self._open_new_branch_dialog
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            bar, text="Configurar Tablas y Herencia FK", fg_color="#7C3AED", hover_color="#6D28D9", corner_radius=8,
            command=self._open_branch_tables_dialog
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="Pausar / Reanudar", fg_color=WARNING, text_color="#111", corner_radius=8,
                      command=self._toggle_selected_branch_pause).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="Activar / Desactivar", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=self._toggle_selected_branch_active).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="Refrescar", fg_color=BG_CARD,
                      command=self._refresh_branches).pack(side="left")

    # ------------------------------------------------------------------
    # Replicación Forzada Sitio A -> Sitio B (Selección dinámica + Herencia FK)
    # ------------------------------------------------------------------
    def _build_ab_sync_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["ab_sync"] = f

        ctk.CTkLabel(
            f, text="Replicación Forzada (Sitio A → Sitio B)",
            font=ctk.CTkFont(size=22, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(0, 2))
        ctk.CTkLabel(
            f,
            text="Selecciona cualquier tabla de la base origen y decide explícitamente qué tablas heredadas (FK) deseas transmitir.",
            font=ctk.CTkFont(size=12), text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 8))

        # --- Selección Sitio A -> Sitio B ---
        top_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        top_card.pack(fill="x", pady=(0, 8))

        sel_row = ctk.CTkFrame(top_card, fg_color="transparent")
        sel_row.pack(fill="x", padx=14, pady=10)

        ctk.CTkLabel(sel_row, text="Sitio A (Origen):", font=ctk.CTkFont(size=12, weight="bold"), text_color=ACCENT).pack(side="left", padx=(0, 6))
        self._ab_source = ctk.CTkOptionMenu(
            sel_row, values=[self.settings.db_source_schema], width=155,
            fg_color=INPUT_BG, button_color=BG_CARD, button_hover_color="#293548", height=32,
            command=lambda _v: self._refresh_ab_tables(),
        )
        self._ab_source.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(sel_row, text="→", font=ctk.CTkFont(size=18, weight="bold"), text_color=TEXT_MUTED).pack(side="left", padx=(0, 12))

        ctk.CTkLabel(sel_row, text="Sitio B (Destino):", font=ctk.CTkFont(size=12, weight="bold"), text_color=SUCCESS).pack(side="left", padx=(0, 6))
        self._ab_dest = ctk.CTkOptionMenu(
            sel_row, values=["adn001"], width=155,
            fg_color=INPUT_BG, button_color=BG_CARD, button_hover_color="#293548", height=32
        )
        self._ab_dest.pack(side="left", padx=(0, 12))

        ctk.CTkButton(
            sel_row, text="↻ Cargar esquemas y tablas", width=185, height=32,
            fg_color=BG_CARD, hover_color="#293548", command=self._refresh_ab_schemas
        ).pack(side="left")

        # --- Dos paneles lado a lado: Tablas disponibles | Herencia FK detectada ---
        split = ctk.CTkFrame(f, fg_color="transparent")
        split.pack(fill="both", expand=True, pady=(0, 8))
        split.grid_columnconfigure(0, weight=1)
        split.grid_columnconfigure(1, weight=1)
        split.grid_rowconfigure(0, weight=1)

        # Panel izquierdo: selector dinámico de tablas
        left_card = ctk.CTkFrame(
            split, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        left_card.grid_rowconfigure(2, weight=1)
        left_card.grid_columnconfigure(0, weight=1)

        lhdr = ctk.CTkFrame(left_card, fg_color="transparent")
        lhdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        self._ab_tbl_count_lbl = ctk.CTkLabel(
            lhdr, text="Tablas en origen (0 seleccionadas)",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_LIGHT
        )
        self._ab_tbl_count_lbl.pack(side="left")

        lfilt = ctk.CTkFrame(left_card, fg_color="transparent")
        lfilt.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        self._ab_search = ctk.CTkEntry(
            lfilt, placeholder_text="Buscar tabla...", fg_color=INPUT_BG, border_color=BORDER_SUBTLE, height=28
        )
        self._ab_search.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._ab_search.bind("<KeyRelease>", lambda _e: self._render_ab_table_list())
        ctk.CTkButton(lfilt, text="12 Maestras", width=86, height=28, fg_color=BG_CARD,
                      command=lambda: self._set_ab_tables("masters")).pack(side="left", padx=(0, 4))
        ctk.CTkButton(lfilt, text="Todas", width=56, height=28, fg_color=BG_CARD,
                      command=lambda: self._set_ab_tables("all")).pack(side="left", padx=(0, 4))
        ctk.CTkButton(lfilt, text="Ninguna", width=66, height=28, fg_color=BG_CARD,
                      command=lambda: self._set_ab_tables("none")).pack(side="left")

        self._ab_tbl_scroll = ctk.CTkScrollableFrame(left_card, fg_color=INPUT_BG, corner_radius=8)
        self._ab_tbl_scroll.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 10))
        self._ab_all_tables: List[str] = [t.name for t in MASTER_TABLES]
        self._ab_table_vars: Dict[str, tk.BooleanVar] = {
            t.name: tk.BooleanVar(value=True) for t in MASTER_TABLES
        }
        self._render_ab_table_list()

        # Panel derecho: herencia FK detectada (usuario decide qué transmitir)
        right_card = ctk.CTkFrame(
            split, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        right_card.grid_rowconfigure(2, weight=1)
        right_card.grid_columnconfigure(0, weight=1)

        rhdr = ctk.CTkFrame(right_card, fg_color="transparent")
        rhdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        self._ab_fk_count_lbl = ctk.CTkLabel(
            rhdr, text="Herencia FK detectada (0 tablas padre)",
            font=ctk.CTkFont(size=12, weight="bold"), text_color="#C084FC"
        )
        self._ab_fk_count_lbl.pack(side="left")

        rfilt = ctk.CTkFrame(right_card, fg_color="transparent")
        rfilt.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        ctk.CTkButton(
            rfilt, text="Detectar herencia (FK)", height=28, fg_color="#7C3AED", hover_color="#6D28D9",
            command=self._detect_ab_fk_inheritance
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(rfilt, text="Incluir toda", width=84, height=28, fg_color=BG_CARD,
                      command=lambda: self._set_ab_fk_all(True)).pack(side="left", padx=(0, 4))
        ctk.CTkButton(rfilt, text="Omitir toda", width=84, height=28, fg_color=BG_CARD,
                      command=lambda: self._set_ab_fk_all(False)).pack(side="left")

        self._ab_fk_scroll = ctk.CTkScrollableFrame(right_card, fg_color=INPUT_BG, corner_radius=8)
        self._ab_fk_scroll.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 10))
        self._ab_fk_vars: Dict[str, tk.BooleanVar] = {}
        self._ab_fk_details: List[Dict[str, Any]] = []
        ctk.CTkLabel(
            self._ab_fk_scroll,
            text="Presiona 'Detectar herencia (FK)' para listar los catálogos padre referenciados por tus tablas seleccionadas.",
            font=ctk.CTkFont(size=11), text_color=TEXT_MUTED, wraplength=380, justify="left"
        ).pack(anchor="w", padx=8, pady=8)

        # --- Acciones + Progreso ---
        bottom_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        bottom_card.pack(fill="x", pady=(0, 6))

        act_row = ctk.CTkFrame(bottom_card, fg_color="transparent")
        act_row.pack(fill="x", padx=14, pady=(10, 6))
        self._ab_btn_dry = ctk.CTkButton(
            act_row, text="Analizar A → B (Dry-Run)", fg_color=ACCENT, hover_color=ACCENT_HOVER,
            height=34, command=lambda: self._run_ab_sync_async(apply_fixes=False)
        )
        self._ab_btn_dry.pack(side="left", padx=(0, 10))
        self._ab_btn_apply = ctk.CTkButton(
            act_row, text="Forzar Replicación A → B", fg_color=WARNING, text_color="#111827",
            hover_color="#D97706", height=34, command=lambda: self._run_ab_sync_async(apply_fixes=True)
        )
        self._ab_btn_apply.pack(side="left", padx=(0, 14))
        self._ab_fk_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            act_row,
            text="Transmitir tablas FK marcadas antes de replicar",
            variable=self._ab_fk_var,
            checkbox_width=18,
            checkbox_height=18,
            font=ctk.CTkFont(size=11),
            fg_color=SUCCESS,
        ).pack(side="left")

        prog_row = ctk.CTkFrame(bottom_card, fg_color="transparent")
        prog_row.pack(fill="x", padx=14, pady=(0, 10))
        prog_row.grid_columnconfigure(0, weight=1)
        self._ab_progress = ctk.CTkProgressBar(prog_row, height=11, progress_color=ACCENT, fg_color=INPUT_BG)
        self._ab_progress.set(0)
        self._ab_progress.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self._ab_pct_lbl = ctk.CTkLabel(
            prog_row, text="0%", font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=ACCENT, width=48
        )
        self._ab_pct_lbl.grid(row=0, column=1, sticky="e")
        self._ab_status_lbl = ctk.CTkLabel(
            prog_row, text="En espera — seleccione Sitio A, Sitio B y las tablas a replicar.",
            font=ctk.CTkFont(size=11), text_color=TEXT_MUTED,
            wraplength=880, justify="left", anchor="w",
        )
        self._ab_status_lbl.grid(row=1, column=0, columnspan=2, sticky="w", pady=(3, 0))

        cols = ("tabla", "orig", "dest", "falt", "extra", "hash", "fix")
        self._ab_tree = ttk.Treeview(f, columns=cols, show="headings", style="Tech.Treeview", height=6)
        for c, (t, w) in {
            "tabla": ("Tabla", 170), "orig": ("Origen (A)", 90), "dest": ("Destino (B)", 90),
            "falt": ("Faltantes", 85), "extra": ("Extra en B", 85),
            "hash": ("Diff Hash", 85), "fix": ("Aplicados", 90),
        }.items():
            self._ab_tree.heading(c, text=t)
            self._ab_tree.column(c, width=w, anchor="w")
        self._ab_tree.pack(fill="x")

    def _update_ab_selected_count(self) -> None:
        sel = sum(1 for v in self._ab_table_vars.values() if v.get())
        self._ab_tbl_count_lbl.configure(
            text=f"Tablas en origen ({len(self._ab_all_tables)} total · {sel} seleccionadas)"
        )

    def _render_ab_table_list(self) -> None:
        for w in self._ab_tbl_scroll.winfo_children():
            w.destroy()
        term = self._ab_search.get().strip().lower() if hasattr(self, "_ab_search") else ""
        shown = [t for t in self._ab_all_tables if not term or term in t.lower()]
        for tbl in shown:
            var = self._ab_table_vars.setdefault(tbl, tk.BooleanVar(value=False))
            cb = ctk.CTkCheckBox(
                self._ab_tbl_scroll,
                text=tbl,
                variable=var,
                checkbox_width=17,
                checkbox_height=17,
                font=ctk.CTkFont(family="Consolas", size=11),
                fg_color=ACCENT,
                hover_color=ACCENT_HOVER,
                command=self._update_ab_selected_count,
            )
            cb.pack(anchor="w", padx=6, pady=2)
        self._update_ab_selected_count()

    def _set_ab_tables(self, mode: str) -> None:
        masters = {t.name.lower() for t in MASTER_TABLES}
        term = self._ab_search.get().strip().lower() if hasattr(self, "_ab_search") else ""
        for tbl in self._ab_all_tables:
            var = self._ab_table_vars.setdefault(tbl, tk.BooleanVar(value=False))
            if mode == "all":
                if not term or term in tbl.lower():
                    var.set(True)
            elif mode == "none":
                var.set(False)
            elif mode == "masters":
                var.set(tbl.lower() in masters)
        self._update_ab_selected_count()

    def _set_ab_fk_all(self, value: bool) -> None:
        for v in self._ab_fk_vars.values():
            v.set(value)

    def _detect_ab_fk_inheritance(self) -> None:
        src = self._ab_source.get().strip()
        selected = [t for t, v in self._ab_table_vars.items() if v.get()]
        if not selected:
            messagebox.showwarning("Sin tablas", "Selecciona al menos una tabla para detectar herencia FK.")
            return

        self._ab_fk_count_lbl.configure(text="Escaneando herencia FK...")

        def _job() -> None:
            try:
                conn = connect_mariadb(self.settings, schema=src, autocommit=True)
                try:
                    details = discover_fk_dependencies_detail(conn, src, selected)
                finally:
                    conn.close()

                def _render() -> None:
                    for w in self._ab_fk_scroll.winfo_children():
                        w.destroy()
                    self._ab_fk_details = details
                    new_vars: Dict[str, tk.BooleanVar] = {}
                    if not details:
                        self._ab_fk_count_lbl.configure(text="Herencia FK detectada (0 tablas padre)")
                        ctk.CTkLabel(
                            self._ab_fk_scroll,
                            text="✓ Las tablas seleccionadas no dependen de otras tablas padre externas.",
                            font=ctk.CTkFont(size=11), text_color=SUCCESS, wraplength=380, justify="left"
                        ).pack(anchor="w", padx=8, pady=8)
                        return

                    self._ab_fk_count_lbl.configure(
                        text=f"Herencia FK detectada ({len(details)} tablas padre)"
                    )
                    for item in details:
                        tbl = item["table"]
                        refs = ", ".join(item["referenced_by"])
                        prev = self._ab_fk_vars.get(tbl)
                        var = tk.BooleanVar(value=prev.get() if prev is not None else True)
                        new_vars[tbl] = var
                        row = ctk.CTkFrame(self._ab_fk_scroll, fg_color="transparent")
                        row.pack(fill="x", padx=6, pady=2)
                        ctk.CTkCheckBox(
                            row,
                            text=tbl,
                            variable=var,
                            checkbox_width=17,
                            checkbox_height=17,
                            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
                            fg_color="#7C3AED",
                            hover_color="#6D28D9",
                        ).pack(anchor="w")
                        ctk.CTkLabel(
                            row,
                            text=f"   ↳ requerida por: {refs}",
                            font=ctk.CTkFont(size=10),
                            text_color=TEXT_MUTED,
                            wraplength=360,
                            justify="left",
                        ).pack(anchor="w", padx=(18, 0))
                    self._ab_fk_vars = new_vars

                self.after(0, _render)
            except Exception as exc:
                self.after(
                    0,
                    lambda: (
                        self._ab_fk_count_lbl.configure(text="Error detectando herencia FK"),
                        messagebox.showerror("Herencia FK", str(exc)),
                    ),
                )

        threading.Thread(target=_job, daemon=True).start()

    def _refresh_ab_tables(self) -> None:
        src = self._ab_source.get().strip()
        if not src:
            return

        def _load() -> None:
            try:
                conn = connect_mariadb(self.settings, schema=src, autocommit=True)
                try:
                    tables = list_schema_tables(conn, src)
                finally:
                    conn.close()
                masters = {t.name.lower() for t in MASTER_TABLES}

                def _apply() -> None:
                    prev_selected = {t for t, v in self._ab_table_vars.items() if v.get()}
                    self._ab_all_tables = tables
                    self._ab_table_vars = {
                        t: tk.BooleanVar(value=(t in prev_selected) if prev_selected else (t.lower() in masters))
                        for t in tables
                    }
                    self._render_ab_table_list()

                self.after(0, _apply)
            except Exception as exc:
                self.after(0, lambda: self._ab_status_lbl.configure(text=f"Error listando tablas: {exc}", text_color=DANGER))

        threading.Thread(target=_load, daemon=True).start()

    def _refresh_ab_schemas(self) -> None:
        def _load() -> None:
            try:
                schemas = list_available_schemas(self.settings)
                if not schemas:
                    return
                def _apply() -> None:
                    self._ab_source.configure(values=schemas)
                    self._ab_dest.configure(values=schemas)
                    if self.settings.db_source_schema in schemas:
                        self._ab_source.set(self.settings.db_source_schema)
                    others = [s for s in schemas if s.lower() != self._ab_source.get().lower()]
                    if others and self._ab_dest.get() not in schemas:
                        self._ab_dest.set(others[0])
                    elif others and self._ab_dest.get() == self._ab_source.get():
                        self._ab_dest.set(others[0])
                    self._refresh_ab_tables()
                self.after(0, _apply)
            except Exception as exc:
                self.after(0, lambda: self._ab_status_lbl.configure(text=f"Error cargando esquemas: {exc}", text_color=DANGER))
        threading.Thread(target=_load, daemon=True).start()

    def _run_ab_sync_async(self, apply_fixes: bool) -> None:
        if self._task_running:
            messagebox.showwarning("Tarea en curso", "Ya hay una verificación o replicación en ejecución. Espera a que termine.")
            return

        src = self._ab_source.get().strip()
        dst = self._ab_dest.get().strip()
        if not src or not dst or src.lower() == dst.lower():
            messagebox.showwarning("Esquemas inválidos", "El Sitio A (origen) y el Sitio B (destino) deben ser distintos.")
            return

        selected = [name for name, var in self._ab_table_vars.items() if var.get()]
        if not selected:
            messagebox.showwarning("Sin tablas", "Selecciona al menos una tabla para continuar.")
            return

        use_fk = bool(self._ab_fk_var.get())
        chosen_fk_parents: Optional[List[str]] = None
        if use_fk and self._ab_fk_vars:
            chosen_fk_parents = [t for t, v in self._ab_fk_vars.items() if v.get()]

        if apply_fixes:
            fk_msg = (
                f"  Herencia FK elegida ({len(chosen_fk_parents)}): {', '.join(chosen_fk_parents[:4])}{'...' if len(chosen_fk_parents) > 4 else ''}\n"
                if chosen_fk_parents is not None
                else f"  Auto-FK: {'ACTIVADO (todas)' if use_fk else 'OMITIDO'}\n"
            )
            ok = messagebox.askyesno(
                "Confirmar Replicación Forzada",
                f"Se aplicarán INSERT / UPDATE (sin DELETE físico) desde:\n\n"
                f"  Sitio A (origen):  {src}\n"
                f"  Sitio B (destino): {dst}\n"
                f"  Tablas ({len(selected)}): {', '.join(selected[:4])}{'...' if len(selected) > 4 else ''}\n"
                f"{fk_msg}\n"
                f"¿Deseas continuar?",
            )
            if not ok:
                return

        self._task_running = True
        self._ab_btn_dry.configure(state="disabled")
        self._ab_btn_apply.configure(state="disabled")
        self._set_progress(0.0, f"Iniciando {'replicación' if apply_fixes else 'análisis'} {src} → {dst}...", ACCENT)

        def _job() -> None:
            try:
                reps = run_forced_ab_sync(
                    self.settings,
                    source_schema=src,
                    dest_schema=dst,
                    table_names=selected,
                    apply_fixes=apply_fixes,
                    sync_fk_parents=use_fk,
                    fk_parent_tables=chosen_fk_parents,
                    progress_callback=lambda pct, cur, tot, msg: self._set_progress(pct, msg, WARNING if apply_fixes else ACCENT),
                )
                def _done() -> None:
                    for i in self._ab_tree.get_children():
                        self._ab_tree.delete(i)
                    for r in reps:
                        self._ab_tree.insert(
                            "", "end",
                            values=(
                                r.tabla, r.conteo_origen, r.conteo_destino,
                                r.faltantes_destino, r.extra_destino, r.diferencias_hash, r.reconciliados
                            ),
                        )
                    fixed = sum(r.reconciliados for r in reps)
                    diffs = sum(1 for r in reps if r.has_drift)
                    self._set_progress(
                        1.0,
                        f"Finalizado {src} → {dst}: {len(reps)} tablas | {diffs} con diferencias | {fixed} registros aplicados",
                        SUCCESS,
                    )
                self.after(0, _done)
            except Exception as exc:
                self._set_progress(0.0, f"Error en A → B: {exc}", DANGER)
                self.after(0, lambda: messagebox.showerror("Replicación A → B", str(exc)))
            finally:
                def _unlock() -> None:
                    self._task_running = False
                    self._ab_btn_dry.configure(state="normal")
                    self._ab_btn_apply.configure(state="normal")
                self.after(0, _unlock)

        threading.Thread(target=_job, daemon=True).start()

    # ------------------------------------------------------------------
    # Documentos / CXC (Sucursales -> Maestro en adn_doccli)
    # ------------------------------------------------------------------
    def _build_doccli_view(self) -> None:
        f = ctk.CTkScrollableFrame(self._main, fg_color="transparent")
        self._frames["doccli"] = f

        ctk.CTkLabel(
            f, text="Documentos / CXC (Sucursales → Maestro)",
            font=ctk.CTkFont(size=24, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(0, 2))
        ctk.CTkLabel(
            f,
            text="Configura qué tipos de documento en adn_doccli viajan de cada sucursal al maestro, su correlativo y fórmula de comentario.",
            font=ctk.CTkFont(size=12), text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 10))

        # --- Card 1: Reglas activas ---
        list_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        list_card.pack(fill="x", pady=(0, 10))
        ctk.CTkFrame(list_card, height=3, fg_color=ACCENT, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        cols = ("id", "suc", "orig", "dest", "dev_orig", "dev_dest", "modo", "campo", "activa", "ultimo")
        self._doc_tree = ttk.Treeview(list_card, columns=cols, show="headings", style="Tech.Treeview", height=6)
        for c, (t, w) in {
            "id": ("ID", 42), "suc": ("Sucursal", 78), "orig": ("Tipo Origen", 82),
            "dest": ("Tipo Destino", 82), "dev_orig": ("DEV Origen", 82), "dev_dest": ("DEV Destino", 82),
            "modo": ("Numeración", 130), "campo": ("Comentario", 110),
            "activa": ("Activa", 52), "ultimo": ("Último Sync", 125),
        }.items():
            self._doc_tree.heading(c, text=t)
            self._doc_tree.column(c, width=w, anchor="w")
        self._doc_tree.bind("<<TreeviewSelect>>", self._on_select_doccli_rule)
        self._doc_tree.pack(fill="x", padx=12, pady=(0, 8))

        lbar = ctk.CTkFrame(list_card, fg_color="transparent")
        lbar.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkButton(lbar, text="Activar / Pausar", fg_color=WARNING, text_color="#111827", corner_radius=8,
                      height=30, command=self._toggle_selected_doccli_rule).pack(side="left", padx=(0, 6))
        ctk.CTkButton(lbar, text="Eliminar regla", fg_color=DANGER, hover_color="#DC2626", corner_radius=8,
                      height=30, command=self._delete_selected_doccli_rule).pack(side="left", padx=(0, 6))
        ctk.CTkButton(lbar, text="↻ Refrescar", fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      height=30, command=self._refresh_doccli_view).pack(side="left")

        # --- Card 2: Editor de regla ---
        ed_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        ed_card.pack(fill="x", pady=(0, 10))
        ctk.CTkFrame(ed_card, height=3, fg_color="#A855F7", corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkLabel(
            ed_card, text="Nueva / Editar regla de mapeo",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", padx=14, pady=(0, 6))

        grid = ctk.CTkFrame(ed_card, fg_color="transparent")
        grid.pack(fill="x", padx=8)
        grid.grid_columnconfigure((0, 1, 2, 3), weight=1)

        # Sucursal origen
        s_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        s_wrap.grid(row=0, column=0, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(s_wrap, text="Sucursal origen", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 2))
        self._doc_suc = ctk.CTkOptionMenu(
            s_wrap, values=["ADN001"], fg_color=INPUT_BG, button_color=BG_CARD,
            button_hover_color="#293548", height=32, command=lambda _v: self._refresh_doccli_tipodocs()
        )
        self._doc_suc.pack(fill="x")

        # Tipo origen
        to_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        to_wrap.grid(row=0, column=1, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(to_wrap, text="Tipo doc. origen (o coma: NEN,FAV)", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 2))
        to_row = ctk.CTkFrame(to_wrap, fg_color="transparent")
        to_row.pack(fill="x")
        self._doc_tipo_orig = ctk.CTkComboBox(
            to_row, values=["NEN"], fg_color=INPUT_BG, border_color=BORDER_SUBTLE, height=32
        )
        self._doc_tipo_orig.set("NEN")
        self._doc_tipo_orig.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            to_row, text="☑", width=34, height=32, fg_color="#7C3AED", hover_color="#6D28D9",
            command=lambda: self._open_tipodoc_picker_dialog("orig"),
        ).pack(side="left", padx=(4, 0))

        # Tipo destino en master
        td_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        td_wrap.grid(row=0, column=2, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(td_wrap, text="Tipo destino (1 o coma: NEND,FAVD)", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 2))
        td_row = ctk.CTkFrame(td_wrap, fg_color="transparent")
        td_row.pack(fill="x")
        self._doc_tipo_dest = ctk.CTkComboBox(
            td_row, values=["NEND"], fg_color=INPUT_BG, border_color=BORDER_SUBTLE, height=32
        )
        self._doc_tipo_dest.set("NEND")
        self._doc_tipo_dest.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            td_row, text="☑", width=34, height=32, fg_color="#7C3AED", hover_color="#6D28D9",
            command=lambda: self._open_tipodoc_picker_dialog("dest"),
        ).pack(side="left", padx=(4, 0))

        # Modo numeración
        m_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        m_wrap.grid(row=0, column=3, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(m_wrap, text="DCL_NUMERO en Master", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 2))
        self._doc_modo = ctk.CTkOptionMenu(
            m_wrap, values=["CORRELATIVO_MASTER", "COPIA_ORIGEN"],
            fg_color=INPUT_BG, button_color=BG_CARD, button_hover_color="#293548", height=32
        )
        self._doc_modo.set("CORRELATIVO_MASTER")
        self._doc_modo.pack(fill="x")

        # Fila 2: DEV origen, DEV destino y campo comentario
        dvo_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        dvo_wrap.grid(row=1, column=0, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(
            dvo_wrap, text="DEV origen (o coma: DEVN,DEV)",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#C084FC"
        ).pack(anchor="w", pady=(0, 2))
        dvo_row = ctk.CTkFrame(dvo_wrap, fg_color="transparent")
        dvo_row.pack(fill="x")
        self._doc_dev_orig = ctk.CTkComboBox(
            dvo_row, values=[""], fg_color=INPUT_BG, border_color=BORDER_SUBTLE, height=32
        )
        self._doc_dev_orig.set("")
        self._doc_dev_orig.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            dvo_row, text="☑", width=34, height=32, fg_color="#7C3AED", hover_color="#6D28D9",
            command=lambda: self._open_tipodoc_picker_dialog("dev_orig"),
        ).pack(side="left", padx=(4, 0))

        dvd_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        dvd_wrap.grid(row=1, column=1, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(
            dvd_wrap, text="DEV destino (1 o coma: DEVND,DEVD)",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#C084FC"
        ).pack(anchor="w", pady=(0, 2))
        dvd_row = ctk.CTkFrame(dvd_wrap, fg_color="transparent")
        dvd_row.pack(fill="x")
        self._doc_dev_dest = ctk.CTkComboBox(
            dvd_row, values=[""], fg_color=INPUT_BG, border_color=BORDER_SUBTLE, height=32
        )
        self._doc_dev_dest.set("")
        self._doc_dev_dest.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            dvd_row, text="☑", width=34, height=32, fg_color="#7C3AED", hover_color="#6D28D9",
            command=lambda: self._open_tipodoc_picker_dialog("dev_dest"),
        ).pack(side="left", padx=(4, 0))

        self._doc_campo = self._make_field(grid, 1, 2, "Campo comentario destino", "DCL_DESCRIDOWN", placeholder="DCL_DESCRIDOWN")

        # Fila 3: Fórmula SQL a todo lo ancho
        f_wrap = ctk.CTkFrame(grid, fg_color="transparent")
        f_wrap.grid(row=2, column=0, columnspan=4, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(
            f_wrap,
            text="Fórmula SQL (@Sucursal, DCL_TDT_CODIGO, DCL_NUMERO, DCL_VEN_CODIGO, VEN_NOMBRE, DCL_CLT_CODIGO, CLT_NOMBRE)",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 2))
        self._doc_formula = ctk.CTkEntry(
            f_wrap, fg_color=INPUT_BG, border_color=BORDER_SUBTLE,
            text_color="#38BDF8", font=ctk.CTkFont(family="Consolas", size=11), height=34
        )
        self._doc_formula.insert(0, DEFAULT_COMMENT_FORMULA)
        self._doc_formula.pack(fill="x")

        ebtns = ctk.CTkFrame(ed_card, fg_color="transparent")
        ebtns.pack(fill="x", padx=14, pady=(8, 12))
        ctk.CTkButton(ebtns, text="Guardar regla", fg_color=SUCCESS, hover_color="#059669", corner_radius=8,
                      command=self._save_doccli_rule_from_form).pack(side="left", padx=(0, 8))
        ctk.CTkButton(ebtns, text="Probar fórmula", fg_color="#7C3AED", hover_color="#6D28D9", corner_radius=8,
                      command=self._preview_doccli_formula).pack(side="left", padx=(0, 8))
        ctk.CTkButton(ebtns, text="Cargar tipos doc.", fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      command=self._refresh_doccli_tipodocs).pack(side="left")

        # --- Card 3: Ejecución y progreso ---
        run_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        run_card.pack(fill="x", pady=(0, 8))
        ctk.CTkFrame(run_card, height=3, fg_color=SUCCESS, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        rbar = ctk.CTkFrame(run_card, fg_color="transparent")
        rbar.pack(fill="x", padx=14, pady=(0, 8))
        self._doc_btn_dry = ctk.CTkButton(
            rbar, text="Analizar pendientes (Dry-Run)", fg_color=ACCENT, hover_color=ACCENT_HOVER,
            corner_radius=8, command=lambda: self._run_doccli_sync_async(dry_run=True)
        )
        self._doc_btn_dry.pack(side="left", padx=(0, 8))
        self._doc_btn_run = ctk.CTkButton(
            rbar, text="Sincronizar hacia Master", fg_color=WARNING, text_color="#111827",
            hover_color="#D97706", corner_radius=8, command=lambda: self._run_doccli_sync_async(dry_run=False)
        )
        self._doc_btn_run.pack(side="left", padx=(0, 16))

        auto_pill = ctk.CTkFrame(run_card, fg_color=INPUT_BG, corner_radius=10)
        auto_pill.pack(fill="x", padx=14, pady=(0, 8))
        abar = ctk.CTkFrame(auto_pill, fg_color="transparent")
        abar.pack(fill="x", padx=12, pady=8)
        self._sw_doccli_auto = ctk.CTkSwitch(
            abar, text="Sync automático CXC", progress_color=SUCCESS,
            command=self._toggle_doccli_auto,
        )
        self._sw_doccli_auto.pack(side="left", padx=(0, 14))
        ctk.CTkLabel(abar, text="Cada:", text_color=TEXT_MUTED).pack(side="left", padx=(0, 6))
        self._doc_interval_entry = ctk.CTkEntry(
            abar, width=68, placeholder_text="1m", fg_color=BG_CARD, border_color=BORDER_SUBTLE, height=28
        )
        self._doc_interval_entry.insert(0, "1m")
        self._doc_interval_entry.pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            abar, text="Aplicar", width=66, height=28, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            corner_radius=7, command=self._apply_doccli_interval
        ).pack(side="left", padx=(0, 6))
        for plbl, psec in (("30s", 30), ("1m", 60), ("5m", 300), ("15m", 900)):
            ctk.CTkButton(
                abar, text=plbl, width=42, height=26, fg_color=BG_CARD, hover_color="#293548",
                corner_radius=7, command=lambda s=psec: self._save_doccli_interval(s)
            ).pack(side="left", padx=(0, 4))
        self._doc_auto_lbl = ctk.CTkLabel(
            abar, text="Inactivo", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED
        )
        self._doc_auto_lbl.pack(side="right")

        ppill = ctk.CTkFrame(run_card, fg_color=INPUT_BG, corner_radius=10)
        ppill.pack(fill="x", padx=14, pady=(0, 12))
        ppill.grid_columnconfigure(0, weight=1)
        self._doc_progress = ctk.CTkProgressBar(ppill, height=11, progress_color=ACCENT, fg_color=BG_CARD)
        self._doc_progress.set(0)
        self._doc_progress.grid(row=0, column=0, sticky="ew", padx=(12, 10), pady=(10, 4))
        self._doc_pct_lbl = ctk.CTkLabel(
            ppill, text="0%", font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=ACCENT, width=48
        )
        self._doc_pct_lbl.grid(row=0, column=1, sticky="e", padx=(0, 12), pady=(10, 4))
        self._doc_status_lbl = ctk.CTkLabel(
            ppill, text="Listo para analizar o sincronizar documentos CXC.",
            font=ctk.CTkFont(size=11), text_color=TEXT_MUTED, wraplength=880, justify="left", anchor="w",
        )
        self._doc_status_lbl.grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))

        self._doc_rules_cache: Dict[str, Any] = {}
        self._doc_branch_schemas: Dict[str, str] = {}

    def _refresh_doccli_view(self) -> None:
        for i in self._doc_tree.get_children():
            self._doc_tree.delete(i)
        self._doc_rules_cache.clear()
        try:
            conn = connect_mariadb(self.settings)
            with conn.cursor() as cur:
                cur.execute("SELECT SUC_CODIGO, SCHEMA_DESTINO FROM adn_sucursales_sync ORDER BY PRIORIDAD ASC, SUC_CODIGO ASC")
                brs = cur.fetchall()
            self._doc_branch_schemas = {str(r["SUC_CODIGO"]): str(r["SCHEMA_DESTINO"]) for r in brs}
            codes = list(self._doc_branch_schemas.keys())
            if codes:
                self._doc_suc.configure(values=codes)
                if self._doc_suc.get() not in codes:
                    self._doc_suc.set(codes[0])
            rules = list_doccli_rules(conn, only_active=False)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT CLAVE, VALOR FROM adn_sync_config "
                    "WHERE CLAVE IN ('DOCCLI_AUTO_SYNC', 'DOCCLI_INTERVAL_SEC')"
                )
                dcfg = {str(r["CLAVE"]): str(r["VALOR"]) for r in cur.fetchall()}
            conn.close()

            auto_on = dcfg.get("DOCCLI_AUTO_SYNC", "0") == "1"
            try:
                int_sec = max(10, int(float(dcfg.get("DOCCLI_INTERVAL_SEC") or 60)))
            except ValueError:
                int_sec = 60
            if hasattr(self, "_sw_doccli_auto"):
                if auto_on:
                    self._sw_doccli_auto.select()
                else:
                    self._sw_doccli_auto.deselect()
                self._set_entry(self._doc_interval_entry, format_duration_short(int_sec).split(" ")[0])
                self._doc_auto_lbl.configure(
                    text=f"Activo · cada {format_duration_short(int_sec)}" if auto_on else "Inactivo (solo manual)",
                    text_color=SUCCESS if auto_on else TEXT_MUTED,
                )
            for r in rules:
                dev_orig_str, dev_dest_str = split_dev_orig_dest(r.tipodoc_devolucion_permitidos)
                iid = self._doc_tree.insert(
                    "", "end",
                    values=(
                        r.regla_id, r.suc_codigo, r.tipodoc_origen, r.tipodoc_destino,
                        dev_orig_str or "*", dev_dest_str or "-",
                        r.modo_numero, r.campo_comentario or "-", "SI" if r.activa else "NO", r.ultimo_sync_at
                    ),
                )
                self._doc_rules_cache[iid] = r
        except Exception as exc:
            self._doc_status_lbl.configure(
                text=f"Tip: ejecuta 'Crear / Verificar Tablas' primero si faltan tablas de control. Detalle: {exc}",
                text_color=WARNING,
            )

    def _toggle_doccli_auto(self) -> None:
        on = bool(self._sw_doccli_auto.get())
        self._push_db_flag("DOCCLI_AUTO_SYNC", on)
        self._refresh_doccli_view()

    def _save_doccli_interval(self, seconds: int) -> None:
        safe = max(10, int(seconds))
        try:
            conn = connect_mariadb(self.settings, autocommit=True)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO adn_sync_config (CLAVE, VALOR, DESCRIPCION) "
                    "VALUES ('DOCCLI_INTERVAL_SEC', %s, 'Intervalo en segundos para sync automático de Documentos/CXC') "
                    "ON DUPLICATE KEY UPDATE VALOR = VALUES(VALOR)",
                    (str(safe),),
                )
            conn.close()
            self._set_progress(1.0, f"Intervalo automático CXC configurado a {format_duration_short(safe)}.", SUCCESS)
            self._refresh_doccli_view()
        except Exception as exc:
            messagebox.showerror("Intervalo CXC", str(exc))

    def _apply_doccli_interval(self) -> None:
        try:
            sec = parse_duration_seconds(self._doc_interval_entry.get().strip(), default=60)
        except ValueError as exc:
            messagebox.showwarning("Intervalo CXC", str(exc))
            return
        self._save_doccli_interval(sec)

    def _open_tipodoc_picker_dialog(self, target: str) -> None:
        """
        Abre un modal con checkboxes para elegir tipos de documento (origen, destino
        o devoluciones permitidas) mostrando código + descripción desde `adn_tipodoc`.
        """
        is_orig = target in ("orig", "dev_orig")
        suc = self._doc_suc.get().strip()
        schema = (
            self._doc_branch_schemas.get(suc, suc.lower())
            if is_orig
            else self.settings.db_source_schema
        )
        if target == "orig":
            widget = self._doc_tipo_orig
            title = f"Seleccionar Tipos de Documento — Origen ({suc} · {schema})"
        elif target == "dev_orig":
            widget = self._doc_dev_orig
            title = f"Seleccionar DEV Origen ({suc} · {schema})"
        elif target == "dev_dest":
            widget = self._doc_dev_dest
            title = f"Seleccionar DEV Destino — Master ({schema})"
        else:
            widget = self._doc_tipo_dest
            title = f"Seleccionar Tipos de Documento — Master ({schema})"

        current_codes = {
            t.strip().upper()
            for t in (widget.get() or "").split(",")
            if t.strip()
        }

        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.geometry("560x520")
        dlg.minsize(440, 380)
        dlg.configure(fg_color=BG_DARK)
        dlg.grab_set()

        ctk.CTkLabel(
            dlg, text=title,
            font=ctk.CTkFont(size=15, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", padx=16, pady=(14, 6))

        filt = ctk.CTkFrame(dlg, fg_color="transparent")
        filt.pack(fill="x", padx=16, pady=(0, 8))
        search_e = ctk.CTkEntry(
            filt, placeholder_text="Buscar por código o descripción...",
            fg_color=INPUT_BG, border_color=BORDER_SUBTLE, height=30,
        )
        search_e.pack(side="left", fill="x", expand=True, padx=(0, 6))

        scroll = ctk.CTkScrollableFrame(dlg, fg_color=BG_PANEL, corner_radius=10, border_width=1, border_color=BORDER_SUBTLE)
        scroll.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        entries: List[Tuple[str, str]] = []
        vars_map: Dict[str, tk.BooleanVar] = {}

        def _render() -> None:
            for w in scroll.winfo_children():
                w.destroy()
            q = search_e.get().strip().lower()
            shown = 0
            for code, desc in entries:
                if q and q not in code.lower() and q not in desc.lower():
                    continue
                v = vars_map.setdefault(code, tk.BooleanVar(value=(code.upper() in current_codes)))
                label = f"{code}  —  {desc}" if desc else code
                ctk.CTkCheckBox(
                    scroll, text=label, variable=v,
                    checkbox_width=18, checkbox_height=18,
                    font=ctk.CTkFont(family="Consolas", size=11),
                    fg_color="#7C3AED" if is_orig else ACCENT,
                    command=_update_btn,
                ).pack(anchor="w", padx=10, pady=3)
                shown += 1
            if shown == 0:
                ctk.CTkLabel(
                    scroll, text="Sin coincidencias para el filtro actual.",
                    font=ctk.CTkFont(size=11), text_color=TEXT_MUTED,
                ).pack(anchor="w", padx=12, pady=10)
            _update_btn()

        def _set_all(val: bool) -> None:
            q = search_e.get().strip().lower()
            for code, desc in entries:
                if not q or q in code.lower() or q in desc.lower():
                    vars_map.setdefault(code, tk.BooleanVar(value=False)).set(val)
            _update_btn()

        ctk.CTkButton(filt, text="Todos", width=62, height=30, fg_color=BG_CARD, command=lambda: _set_all(True)).pack(side="left", padx=(0, 4))
        ctk.CTkButton(filt, text="Ninguno", width=70, height=30, fg_color=BG_CARD, command=lambda: _set_all(False)).pack(side="left")
        search_e.bind("<KeyRelease>", lambda _e: _render())

        foot = ctk.CTkFrame(dlg, fg_color="transparent")
        foot.pack(fill="x", padx=16, pady=(0, 14))

        apply_btn = ctk.CTkButton(
            foot, text="Aplicar selección (0)", fg_color=SUCCESS, hover_color="#059669",
            height=34, command=lambda: _apply(),
        )
        apply_btn.pack(side="right", padx=(8, 0))
        ctk.CTkButton(foot, text="Cancelar", fg_color=BG_CARD, height=34, command=dlg.destroy).pack(side="right")

        def _update_btn() -> None:
            cnt = sum(1 for v in vars_map.values() if v.get())
            apply_btn.configure(text=f"Aplicar selección ({cnt})")

        def _apply() -> None:
            selected = [code for code, _d in entries if vars_map.get(code) and vars_map[code].get()]
            if not selected and target not in ("dev_orig", "dev_dest"):
                messagebox.showwarning("Selección vacía", "Marca al menos un tipo de documento.", parent=dlg)
                return
            if isinstance(widget, ctk.CTkComboBox):
                widget.set(",".join(selected))
            else:
                self._set_entry(widget, ",".join(selected))
            dlg.destroy()

        ctk.CTkLabel(scroll, text="Cargando tipos de documento...", text_color=TEXT_MUTED).pack(anchor="w", padx=12, pady=10)

        def _load() -> None:
            nonlocal entries
            try:
                conn = connect_mariadb(self.settings, autocommit=True)
                try:
                    loaded = list_tipodoc_entries(conn, schema)
                finally:
                    conn.close()
                entries = loaded
                dlg.after(0, _render)
            except Exception as exc:
                dlg.after(0, lambda: messagebox.showerror("Tipos de documento", str(exc), parent=dlg))

        threading.Thread(target=_load, daemon=True).start()

    def _refresh_doccli_tipodocs(self) -> None:
        suc = self._doc_suc.get().strip()
        br_schema = self._doc_branch_schemas.get(suc, suc.lower())
        def _load() -> None:
            try:
                conn = connect_mariadb(self.settings, autocommit=True)
                orig_codes = list_tipodoc_codes(conn, br_schema)
                dest_codes = list_tipodoc_codes(conn, self.settings.db_source_schema)
                conn.close()
                def _apply() -> None:
                    if orig_codes:
                        self._doc_tipo_orig.configure(values=orig_codes)
                        self._doc_dev_orig.configure(values=[""] + orig_codes)
                    if dest_codes:
                        self._doc_tipo_dest.configure(values=dest_codes)
                        self._doc_dev_dest.configure(values=[""] + dest_codes)
                self.after(0, _apply)
            except Exception:
                pass
        threading.Thread(target=_load, daemon=True).start()

    def _on_select_doccli_rule(self, _evt: Any) -> None:
        sel = self._doc_tree.selection()
        if not sel:
            return
        r = self._doc_rules_cache.get(sel[0])
        if not r:
            return
        self._doc_suc.set(r.suc_codigo)
        self._doc_tipo_orig.set(r.tipodoc_origen)
        self._doc_tipo_dest.set(r.tipodoc_destino)
        self._doc_modo.set(r.modo_numero)
        self._set_entry(self._doc_campo, r.campo_comentario)
        dev_orig_str, dev_dest_str = split_dev_orig_dest(r.tipodoc_devolucion_permitidos)
        self._doc_dev_orig.set(dev_orig_str)
        self._doc_dev_dest.set(dev_dest_str)
        self._set_entry(self._doc_formula, r.formula_comentario)

    def _save_doccli_rule_from_form(self) -> None:
        try:
            dev_combined = combine_dev_orig_dest(
                self._doc_dev_orig.get(),
                self._doc_dev_dest.get(),
            )
            conn = connect_mariadb(self.settings, autocommit=False)
            pairs = save_doccli_rules_batch(
                conn,
                suc_codigo=self._doc_suc.get(),
                tipodoc_origen_raw=self._doc_tipo_orig.get(),
                tipodoc_destino_raw=self._doc_tipo_dest.get(),
                modo_numero=self._doc_modo.get(),
                campo_comentario=self._doc_campo.get(),
                formula_comentario=self._doc_formula.get(),
                activa=True,
                tipodoc_devolucion_permitidos=dev_combined,
            )
            conn.close()
            self._refresh_doccli_view()
            desc = ", ".join(f"{o}→{d}" for o, d in pairs)
            self._doc_status_lbl.configure(
                text=f"✓ {len(pairs)} regla(s) guardada(s): {desc}", text_color=SUCCESS
            )
        except Exception as exc:
            messagebox.showerror("Guardar regla", str(exc))

    def _preview_doccli_formula(self) -> None:
        suc = self._doc_suc.get().strip()
        br_schema = self._doc_branch_schemas.get(suc, suc.lower())
        ok, msg = preview_formula(
            self.settings, suc, br_schema, self._doc_tipo_orig.get().strip(), self._doc_formula.get().strip()
        )
        if ok:
            messagebox.showinfo("Vista previa de fórmula", msg)
        else:
            messagebox.showerror("Vista previa de fórmula", msg)

    def _toggle_selected_doccli_rule(self) -> None:
        sel = self._doc_tree.selection()
        if not sel:
            return
        rid = int(self._doc_tree.item(sel[0])["values"][0])
        conn = connect_mariadb(self.settings, autocommit=False)
        toggle_doccli_rule(conn, rid)
        conn.close()
        self._refresh_doccli_view()

    def _delete_selected_doccli_rule(self) -> None:
        sel = self._doc_tree.selection()
        if not sel:
            return
        rid = int(self._doc_tree.item(sel[0])["values"][0])
        if not messagebox.askyesno("Eliminar regla", f"¿Eliminar la regla #{rid}?"):
            return
        conn = connect_mariadb(self.settings, autocommit=False)
        delete_doccli_rule(conn, rid)
        conn.close()
        self._refresh_doccli_view()

    def _run_doccli_sync_async(self, dry_run: bool) -> None:
        if self._task_running:
            messagebox.showwarning("Tarea en curso", "Ya hay una tarea en ejecución. Espera a que termine.")
            return
        if not dry_run:
            if not messagebox.askyesno(
                "Confirmar sincronización CXC",
                "Se insertarán los documentos pendientes de adn_doccli (y sus movimientos asociados en adn_movcli si existen) "
                "desde las sucursales activas hacia el maestro.\n\n¿Deseas continuar?",
            ):
                return
        self._task_running = True
        self._doc_btn_dry.configure(state="disabled")
        self._doc_btn_run.configure(state="disabled")
        self._set_progress(0.0, "Iniciando sincronización de Documentos / CXC...", ACCENT)

        def _job() -> None:
            try:
                res = sync_doccli_rules(
                    self.settings,
                    dry_run=dry_run,
                    progress_callback=lambda pct, msg: self._set_progress(pct, msg, ACCENT if dry_run else SUCCESS),
                )
                summary_txt = " | ".join(res["details"][:5]) if res["details"] else "Sin detalles."
                self._set_progress(
                    1.0,
                    f"{'Análisis' if dry_run else 'Sync CXC'}: {res['synced']} doccli · {res.get('movcli_synced', 0)} movcli · "
                    f"{res['pending']} pend · {res['errors']} err  ({summary_txt})",
                    SUCCESS if res["errors"] == 0 else WARNING,
                )
                self.after(0, self._refresh_doccli_view)
            except Exception as exc:
                self._set_progress(0.0, f"Error en Documentos / CXC: {exc}", DANGER)
                self.after(0, lambda: messagebox.showerror("Documentos / CXC", str(exc)))
            finally:
                def _unlock() -> None:
                    self._task_running = False
                    self._doc_btn_dry.configure(state="normal")
                    self._doc_btn_run.configure(state="normal")
                self.after(0, _unlock)

        threading.Thread(target=_job, daemon=True).start()

    # ------------------------------------------------------------------
    # Queue & Quarantine
    # ------------------------------------------------------------------
    def _build_queue_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["queue"] = f

        ctk.CTkLabel(
            f, text="Cola Outbox & Cuarentena de DELETE",
            font=ctk.CTkFont(size=24, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(0, 10))

        out_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        out_card.pack(fill="both", expand=True, pady=(0, 10))
        ctk.CTkFrame(out_card, height=3, fg_color=ACCENT, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        cols = ("id", "tabla", "op", "estado", "pk", "fecha")
        self._outbox_tree = ttk.Treeview(out_card, columns=cols, show="headings", style="Tech.Treeview", height=9)
        for c, (t, w) in {
            "id": ("ID", 70), "tabla": ("Tabla", 150), "op": ("Op", 45),
            "estado": ("Estado Global", 120), "pk": ("PK JSON", 320), "fecha": ("Creado", 155),
        }.items():
            self._outbox_tree.heading(c, text=t)
            self._outbox_tree.column(c, width=w, anchor="w")
        self._outbox_tree.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        del_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        del_card.pack(fill="both", expand=True)
        ctk.CTkFrame(del_card, height=3, fg_color="#A855F7", corner_radius=2).pack(fill="x", padx=14, pady=(0, 6))

        ctk.CTkLabel(
            del_card, text="Cuarentena de DELETE",
            font=ctk.CTkFont(size=14, weight="bold"), text_color="#C084FC"
        ).pack(anchor="w", padx=14, pady=(0, 6))

        dcols = ("audit", "tabla", "estado", "pk", "usuario", "fecha")
        self._del_tree = ttk.Treeview(del_card, columns=dcols, show="headings", style="Tech.Treeview", height=6)
        for c, (t, w) in {
            "audit": ("Audit ID", 75), "tabla": ("Tabla", 145), "estado": ("Revisión", 150),
            "pk": ("PK JSON", 240), "usuario": ("Usuario", 130), "fecha": ("Fecha", 140),
        }.items():
            self._del_tree.heading(c, text=t)
            self._del_tree.column(c, width=w, anchor="w")
        self._del_tree.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        bar_pill = ctk.CTkFrame(del_card, fg_color=INPUT_BG, corner_radius=10)
        bar_pill.pack(fill="x", padx=12, pady=(0, 12))
        bar = ctk.CTkFrame(bar_pill, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=8)
        ctk.CTkButton(bar, text="Marcar Baja Lógica", fg_color=SUCCESS, hover_color="#059669", corner_radius=8,
                      command=lambda: self._resolve_delete("APROBADO_BAJA_LOGICA")).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="Descartar DELETE", fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      command=lambda: self._resolve_delete("DESCARTADO")).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="↻ Refrescar", fg_color=ACCENT, hover_color=ACCENT_HOVER, corner_radius=8,
                      command=self._refresh_queue).pack(side="left")

    # ------------------------------------------------------------------
    # Reconcile / Drift
    # ------------------------------------------------------------------
    def _build_reconcile_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["reconcile"] = f

        ctk.CTkLabel(
            f, text="Integridad, Drift y Reconciliación",
            font=ctk.CTkFont(size=24, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(0, 2))
        ctk.CTkLabel(
            f,
            text="Compara conteos y hashes MD5 entre el esquema maestro y las sucursales registradas.",
            font=ctk.CTkFont(size=12), text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 10))

        ctrl_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        ctrl_card.pack(fill="x", pady=(0, 10))
        ctk.CTkFrame(ctrl_card, height=3, fg_color=ACCENT, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        bar = ctk.CTkFrame(ctrl_card, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkLabel(bar, text="Sucursal (vacío=todas):", text_color=TEXT_MUTED).pack(side="left", padx=(0, 6))
        self._rec_branch = ctk.CTkEntry(bar, width=140, placeholder_text="ADN001", fg_color=INPUT_BG, border_color=BORDER_SUBTLE)
        self._rec_branch.pack(side="left", padx=(0, 10))
        self._drift_btn_dry = ctk.CTkButton(
            bar, text="Verificar Drift (Dry-Run)", fg_color=ACCENT, hover_color=ACCENT_HOVER, corner_radius=8,
            command=lambda: self._run_reconcile_async(apply_fixes=False)
        )
        self._drift_btn_dry.pack(side="left", padx=(0, 8))
        self._drift_btn_apply = ctk.CTkButton(
            bar, text="Reconciliar Diferencias", fg_color=WARNING, text_color="#111827", corner_radius=8,
            hover_color="#D97706", command=lambda: self._run_reconcile_async(apply_fixes=True)
        )
        self._drift_btn_apply.pack(side="left", padx=(0, 14))
        self._drift_fk_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            bar,
            text="Auto-sincronizar catálogos FK padres (evita error 1452)",
            variable=self._drift_fk_var,
            checkbox_width=18,
            checkbox_height=18,
            font=ctk.CTkFont(size=11),
            fg_color=SUCCESS,
        ).pack(side="left")

        prog_card = ctk.CTkFrame(ctrl_card, fg_color=INPUT_BG, corner_radius=10)
        prog_card.pack(fill="x", padx=14, pady=(0, 12))
        prog_card.grid_columnconfigure(0, weight=1)
        self._drift_progress = ctk.CTkProgressBar(prog_card, height=11, progress_color=ACCENT, fg_color=BG_CARD)
        self._drift_progress.set(0)
        self._drift_progress.grid(row=0, column=0, sticky="ew", padx=(12, 10), pady=(10, 4))
        self._drift_pct_lbl = ctk.CTkLabel(
            prog_card, text="0%", font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=ACCENT, width=48
        )
        self._drift_pct_lbl.grid(row=0, column=1, sticky="e", padx=(0, 12), pady=(10, 4))
        self._drift_status_lbl = ctk.CTkLabel(
            prog_card, text="Listo para verificar integridad.", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED,
            wraplength=880, justify="left", anchor="w",
        )
        self._drift_status_lbl.grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))

        tbl_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        tbl_card.pack(fill="both", expand=True)
        cols = ("suc", "tabla", "orig", "dest", "falt", "extra", "hash", "fix")
        self._drift_tree = ttk.Treeview(tbl_card, columns=cols, show="headings", style="Tech.Treeview", height=14)
        for c, (t, w) in {
            "suc": ("Sucursal", 90), "tabla": ("Tabla", 155), "orig": ("Origen", 80),
            "dest": ("Destino", 80), "falt": ("Faltantes", 80), "extra": ("Extra", 75),
            "hash": ("Diff Hash", 85), "fix": ("Reconciliados", 100),
        }.items():
            self._drift_tree.heading(c, text=t)
            self._drift_tree.column(c, width=w, anchor="w")
        self._drift_tree.pack(fill="both", expand=True, padx=12, pady=12)

    # ------------------------------------------------------------------
    # Monitor BD (Usuarios conectados y procesos activos)
    # ------------------------------------------------------------------
    def _build_monitor_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["monitor"] = f

        hdr = ctk.CTkFrame(f, fg_color="transparent")
        hdr.pack(fill="x", pady=(0, 8))
        title_col = ctk.CTkFrame(hdr, fg_color="transparent")
        title_col.pack(side="left")
        ctk.CTkLabel(
            title_col, text="Monitor de Rendimiento y Actividad BD",
            font=ctk.CTkFont(size=22, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_col,
            text="Usuarios conectados, procesos activos y consultas en ejecución en MariaDB.",
            font=ctk.CTkFont(size=12), text_color=TEXT_MUTED
        ).pack(anchor="w")

        ctrl = ctk.CTkFrame(hdr, fg_color="transparent")
        ctrl.pack(side="right", anchor="n")
        self._mon_only_active = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            ctrl, text="Ocultar en espera (Sleep)", variable=self._mon_only_active,
            checkbox_width=17, checkbox_height=17, font=ctk.CTkFont(size=11),
            fg_color=ACCENT, command=self._refresh_db_monitor
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            ctrl, text="↻ Escanear ahora", width=130, height=32,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._refresh_db_monitor
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            ctrl, text="Detener proceso", width=122, height=32,
            fg_color=DANGER, hover_color="#DC2626", command=self._kill_selected_process
        ).pack(side="left")

        # KPIs adaptables con barra de acento superior (mismo modelo que Dashboard)
        kgrid = ctk.CTkFrame(f, fg_color="transparent")
        kgrid.pack(fill="x", pady=(0, 10))
        self._mon_grid = kgrid
        self._mon_cards = []
        self._mon_cols = 4
        for i in range(4):
            kgrid.grid_columnconfigure(i, weight=1)

        self._mon_kpis: Dict[str, ctk.CTkLabel] = {}
        mon_cards = [
            ("users", "USUARIOS CONECTADOS", "0", ACCENT, "Sesiones de usuarios distintos"),
            ("conns", "SESIONES / LÍMITE MÁX.", "0 / 0", SUCCESS, "Conexiones abiertas vs. permitidas"),
            ("running", "PROCESOS EN EJECUCIÓN", "0", WARNING, "Consultas corriendo en este momento"),
            ("slow", "CONSULTAS LENTAS / TIEMPO", "0 · -", "#C084FC", "Llamadas lentas · servidor encendido"),
        ]
        for idx, (k, title, val, clr, subtitle) in enumerate(mon_cards):
            crd = ctk.CTkFrame(
                kgrid, fg_color=BG_CARD, border_width=1, border_color=BORDER_SUBTLE,
                corner_radius=12,
            )
            crd.grid(row=0, column=idx, sticky="ew", padx=5, pady=5)
            ctk.CTkFrame(crd, height=3, fg_color=clr, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))
            ctk.CTkLabel(
                crd, text=title, font=ctk.CTkFont(size=10, weight="bold"), text_color=TEXT_MUTED
            ).pack(anchor="w", padx=14, pady=(2, 2))
            lbl = ctk.CTkLabel(
                crd, text=val, font=ctk.CTkFont(size=22, weight="bold"), text_color=clr
            )
            lbl.pack(anchor="w", padx=14)
            ctk.CTkLabel(
                crd, text=subtitle, font=ctk.CTkFont(size=10), text_color="#64748B"
            ).pack(anchor="w", padx=14, pady=(2, 12))
            self._mon_kpis[k] = lbl
            self._mon_cards.append(crd)

        # Resumen por usuario / BD
        ctk.CTkLabel(
            f, text="Actividad agrupada por usuario y base de datos",
            font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(2, 4))

        ucols = ("user", "db", "conns", "act", "max_t")
        self._mon_users_tree = ttk.Treeview(f, columns=ucols, show="headings", style="Tech.Treeview", height=5)
        for c, (t, w) in {
            "user": ("Usuario", 170), "db": ("Base de datos", 150),
            "conns": ("Conexiones", 100), "act": ("Consultas activas", 130),
            "max_t": ("Mayor tiempo (s)", 130),
        }.items():
            self._mon_users_tree.heading(c, text=t)
            self._mon_users_tree.column(c, width=w, anchor="w")
        self._mon_users_tree.pack(fill="x", pady=(0, 8))

        # Procesos activos (PROCESSLIST)
        ctk.CTkLabel(
            f, text="Detalle de procesos activos (haz clic en una fila para ver la consulta completa)",
            font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", pady=(2, 4))

        pcols = ("pid", "user", "host", "db", "cmd", "time", "state", "info")
        self._mon_proc_tree = ttk.Treeview(f, columns=pcols, show="headings", style="Tech.Treeview", height=8)
        for c, (t, w) in {
            "pid": ("PID", 65), "user": ("Usuario", 110), "host": ("Host", 130),
            "db": ("BD", 95), "cmd": ("Comando", 80), "time": ("Seg.", 55),
            "state": ("Estado", 130), "info": ("Consulta SQL", 280),
        }.items():
            self._mon_proc_tree.heading(c, text=t)
            self._mon_proc_tree.column(c, width=w, anchor="w")
        self._mon_proc_tree.bind("<<TreeviewSelect>>", self._on_select_monitor_process)
        self._mon_proc_tree.pack(fill="both", expand=True, pady=(0, 6))

        self._mon_query_box = ctk.CTkTextbox(
            f, height=74, fg_color="#060B16", text_color="#38BDF8",
            font=ctk.CTkFont(family="Consolas", size=11), wrap="word"
        )
        self._mon_query_box.pack(fill="x")
        self._mon_query_box.insert("1.0", "Selecciona un proceso para inspeccionar su consulta SQL completa.")
        self._mon_query_box.configure(state="disabled")
        self._mon_proc_queries: Dict[str, str] = {}

    def _on_select_monitor_process(self, _evt: Any) -> None:
        sel = self._mon_proc_tree.selection()
        if not sel:
            return
        q = self._mon_proc_queries.get(sel[0], "")
        self._mon_query_box.configure(state="normal")
        self._mon_query_box.delete("1.0", tk.END)
        self._mon_query_box.insert("1.0", q or "(sin consulta activa)")
        self._mon_query_box.configure(state="disabled")

    def _refresh_db_monitor(self) -> None:
        only_active = bool(self._mon_only_active.get()) if hasattr(self, "_mon_only_active") else False

        def _job() -> None:
            try:
                snap = fetch_db_monitor_snapshot(self.settings)

                def _apply() -> None:
                    self._mon_kpis["users"].configure(text=str(snap.unique_users))
                    self._mon_kpis["conns"].configure(
                        text=f"{snap.threads_connected} / {snap.max_connections}"
                    )
                    self._mon_kpis["running"].configure(text=str(snap.threads_running))
                    self._mon_kpis["slow"].configure(
                        text=f"{snap.slow_queries} · {format_uptime(snap.uptime_sec)}"
                    )

                    for i in self._mon_users_tree.get_children():
                        self._mon_users_tree.delete(i)
                    for u in snap.users_summary:
                        self._mon_users_tree.insert(
                            "", "end",
                            values=(u.user, u.db, u.connections, u.active_queries, u.max_time_sec),
                        )

                    for i in self._mon_proc_tree.get_children():
                        self._mon_proc_tree.delete(i)
                    self._mon_proc_queries.clear()
                    for p in snap.processes:
                        if only_active and p.command == "Sleep":
                            continue
                        short_q = p.info.replace("\n", " ")[:120]
                        iid = self._mon_proc_tree.insert(
                            "", "end",
                            values=(p.pid, p.user, p.host, p.db, p.command, p.time_sec, p.state, short_q),
                        )
                        self._mon_proc_queries[iid] = p.info

                self.after(0, _apply)
            except Exception as exc:
                self.after(0, lambda: self._set_progress(0.0, f"Error en Monitor BD: {exc}", DANGER))

        threading.Thread(target=_job, daemon=True).start()

    def _kill_selected_process(self) -> None:
        sel = self._mon_proc_tree.selection()
        if not sel:
            messagebox.showinfo("Monitor BD", "Selecciona primero un proceso en la tabla.")
            return
        vals = self._mon_proc_tree.item(sel[0])["values"]
        pid, user, db = vals[0], vals[1], vals[3]
        ok = messagebox.askyesno(
            "Confirmar KILL de proceso",
            f"¿Seguro que deseas finalizar el proceso PID {pid}?\n\nUsuario: {user}\nEsquema: {db}",
        )
        if not ok:
            return
        try:
            kill_db_process(self.settings, int(pid))
            self._refresh_db_monitor()
        except Exception as exc:
            messagebox.showerror("Finalizar proceso", str(exc))

    # ------------------------------------------------------------------
    # Logs
    # ------------------------------------------------------------------
    def _build_logs_view(self) -> None:
        f = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["logs"] = f

        top = ctk.CTkFrame(f, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            top, text="Logs en Vivo (Auditoría SQL)", font=ctk.CTkFont(size=24, weight="bold"), text_color=TEXT_LIGHT
        ).pack(side="left")

        ctk.CTkButton(top, text="↻ Refrescar", width=102, fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      command=self._refresh_logs).pack(side="right", padx=(6, 0))
        ctk.CTkButton(top, text="Copiar", width=78, fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      command=self._copy_logs).pack(side="right", padx=(6, 0))
        ctk.CTkButton(top, text="Limpiar", width=78, fg_color=BG_CARD, hover_color="#293548", corner_radius=8,
                      command=self._clear_logs_view).pack(side="right", padx=(6, 0))

        console_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        console_card.pack(fill="both", expand=True)
        ctk.CTkFrame(console_card, height=3, fg_color=ACCENT, corner_radius=2).pack(fill="x", padx=14, pady=(0, 8))

        fpill = ctk.CTkFrame(console_card, fg_color=INPUT_BG, corner_radius=10)
        fpill.pack(fill="x", padx=12, pady=(0, 8))
        fbar = ctk.CTkFrame(fpill, fg_color="transparent")
        fbar.pack(fill="x", padx=12, pady=8)
        ctk.CTkLabel(fbar, text="Origen:", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(side="left", padx=(0, 6))
        self._log_source = ctk.CTkOptionMenu(
            fbar, values=["Worker Local (memoria)", "Servicio Windows (adn_service.log)"],
            width=245, fg_color=BG_CARD, button_color="#293548", button_hover_color="#334155",
            height=28, command=lambda _v: self._refresh_logs(),
        )
        self._log_source.pack(side="left", padx=(0, 14))

        ctk.CTkLabel(fbar, text="Filtro:", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(side="left", padx=(0, 6))
        self._log_filter = ctk.CTkOptionMenu(
            fbar, values=["Todos", "Solo SQL", "Errores / Warn"],
            width=140, fg_color=BG_CARD, button_color="#293548", button_hover_color="#334155",
            height=28, command=lambda _v: self._refresh_logs(),
        )
        self._log_filter.pack(side="left", padx=(0, 14))

        self._log_show_sql = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            fbar, text="Mostrar sentencias SQL>", variable=self._log_show_sql,
            checkbox_width=17, checkbox_height=17, font=ctk.CTkFont(size=11),
            fg_color=ACCENT, command=self._refresh_logs,
        ).pack(side="left")

        self._log_box = ctk.CTkTextbox(
            console_card, fg_color="#060B16", text_color="#38BDF8",
            font=ctk.CTkFont(family="Consolas", size=11), wrap="word",
        )
        self._log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def _copy_logs(self) -> None:
        try:
            content = self._log_box.get("1.0", tk.END).strip()
            self.clipboard_clear()
            self.clipboard_append(content)
        except Exception:
            pass

    def _clear_logs_view(self) -> None:
        clear_memory_logs()
        self._refresh_logs()

    # ------------------------------------------------------------------
    # Settings & Windows Service (100% Editable para Soporte Técnico)
    # ------------------------------------------------------------------
    def _make_field(
        self,
        parent: Any,
        row: int,
        col: int,
        label: str,
        value: str = "",
        show: str = "",
        placeholder: str = "",
    ) -> ctk.CTkEntry:
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.grid(row=row, column=col, sticky="ew", padx=8, pady=6)
        ctk.CTkLabel(
            wrap, text=label, font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 3))
        entry = ctk.CTkEntry(
            wrap,
            fg_color=INPUT_BG,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_LIGHT,
            placeholder_text=placeholder,
            height=34,
            show=show,
        )
        entry.pack(fill="x")
        if value:
            entry.insert(0, value)
        return entry

    def _build_settings_view(self) -> None:
        outer = ctk.CTkFrame(self._main, fg_color="transparent")
        self._frames["settings"] = outer
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(outer, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(
            head,
            text="Servicio de Windows & Configuración Editable",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=TEXT_LIGHT,
        ).pack(side="left")

        ctk.CTkButton(
            head,
            text="Abrir carpeta de la app",
            fg_color=BG_CARD,
            hover_color="#293548",
            width=165,
            height=32,
            command=self._open_app_folder,
        ).pack(side="right")

        ctk.CTkButton(
            head,
            text=f"Buscar actualizaciones (v{__version__})",
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            width=215,
            height=32,
            command=lambda: self._check_updates_async(manual=True),
        ).pack(side="right", padx=(0, 8))

        f = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        f.grid(row=1, column=0, sticky="nsew")
        f.grid_columnconfigure(0, weight=1)

        # ---- Card 1: Control del Servicio de Windows ----
        svc_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        svc_card.pack(fill="x", pady=(0, 12))

        svc_top = ctk.CTkFrame(svc_card, fg_color="transparent")
        svc_top.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(
            svc_top, text="Control del Servicio de Windows",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=ACCENT
        ).pack(side="left")
        self._svc_badge = ctk.CTkLabel(
            svc_top, text="CONSULTANDO...", font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            fg_color=BG_CARD, text_color=TEXT_MUTED, corner_radius=6, padx=10, pady=3
        )
        self._svc_badge.pack(side="right")

        svc_grid = ctk.CTkFrame(svc_card, fg_color="transparent")
        svc_grid.pack(fill="x", padx=8, pady=(0, 6))
        svc_grid.grid_columnconfigure((0, 1), weight=1)
        self._cfg_svc_name = self._make_field(svc_grid, 0, 0, "Nombre interno del servicio", self.settings.service_name)
        self._cfg_svc_display = self._make_field(svc_grid, 0, 1, "Nombre visible (Windows Services)", self.settings.service_display_name)

        sbar = ctk.CTkFrame(svc_card, fg_color="transparent")
        sbar.pack(fill="x", padx=16, pady=(6, 14))
        ctk.CTkButton(sbar, text="Instalar Servicio", fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=lambda: self._svc_action(install_service, "Instalar")).pack(side="left", padx=(0, 8))
        ctk.CTkButton(sbar, text="Iniciar Servicio", fg_color=SUCCESS,
                      command=lambda: self._svc_action(start_service, "Iniciar")).pack(side="left", padx=(0, 8))
        ctk.CTkButton(sbar, text="Detener Servicio", fg_color=WARNING, text_color="#111",
                      command=lambda: self._svc_action(stop_service, "Detener")).pack(side="left", padx=(0, 8))
        ctk.CTkButton(sbar, text="Desinstalar Servicio", fg_color=DANGER,
                      command=lambda: self._svc_action(remove_service, "Desinstalar")).pack(side="left")

        # ---- Card 2: Conexión MariaDB (100% Editable) ----
        db_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        db_card.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            db_card, text="Cadena de Conexión MariaDB (Editable)",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            db_card, text="Modifica los parámetros y presiona 'Probar conexión' antes de guardar.",
            font=ctk.CTkFont(size=11), text_color=TEXT_MUTED
        ).pack(anchor="w", padx=16, pady=(0, 6))

        db_grid = ctk.CTkFrame(db_card, fg_color="transparent")
        db_grid.pack(fill="x", padx=8)
        db_grid.grid_columnconfigure((0, 1, 2), weight=1)

        self._cfg_db_host = self._make_field(db_grid, 0, 0, "Host / IP", self.settings.db_host, placeholder="127.0.0.1")
        self._cfg_db_port = self._make_field(db_grid, 0, 1, "Puerto", str(self.settings.db_port), placeholder="3306")
        self._cfg_db_schema = self._make_field(db_grid, 0, 2, "Esquema Maestro (Origen)", self.settings.db_source_schema, placeholder="adn")

        self._cfg_db_user = self._make_field(db_grid, 1, 0, "Usuario MariaDB", self.settings.db_user)

        # Password with show/hide toggle
        pw_wrap = ctk.CTkFrame(db_grid, fg_color="transparent")
        pw_wrap.grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkLabel(pw_wrap, text="Contraseña", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 3))
        pw_row = ctk.CTkFrame(pw_wrap, fg_color="transparent")
        pw_row.pack(fill="x")
        self._cfg_db_pass = ctk.CTkEntry(
            pw_row, fg_color=INPUT_BG, border_color=BORDER_SUBTLE, text_color=TEXT_LIGHT, height=34, show="*"
        )
        self._cfg_db_pass.pack(side="left", fill="x", expand=True)
        if self.settings.db_password:
            self._cfg_db_pass.insert(0, self.settings.db_password)
        self._pw_visible = False
        self._pw_btn = ctk.CTkButton(
            pw_row, text="Ver", width=46, height=34, fg_color=BG_CARD, hover_color="#293548",
            command=self._toggle_password_visibility,
        )
        self._pw_btn.pack(side="left", padx=(6, 0))

        cs_wrap = ctk.CTkFrame(db_grid, fg_color="transparent")
        cs_wrap.grid(row=1, column=2, sticky="ew", padx=8, pady=6)
        ctk.CTkLabel(cs_wrap, text="Charset", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 3))
        self._cfg_db_charset = ctk.CTkOptionMenu(
            cs_wrap, values=["latin1", "utf8mb4", "utf8"], fg_color=INPUT_BG,
            button_color=BG_CARD, button_hover_color="#293548", height=34
        )
        self._cfg_db_charset.set(self.settings.db_charset)
        self._cfg_db_charset.pack(fill="x")

        self._cfg_db_cto = self._make_field(db_grid, 2, 0, "Connect Timeout (s)", str(self.settings.db_connect_timeout))
        self._cfg_db_rto = self._make_field(db_grid, 2, 1, "Read Timeout (s)", str(self.settings.db_read_timeout))
        self._cfg_db_wto = self._make_field(db_grid, 2, 2, "Write Timeout (s)", str(self.settings.db_write_timeout))

        db_btns = ctk.CTkFrame(db_card, fg_color="transparent")
        db_btns.pack(fill="x", padx=16, pady=(8, 6))
        ctk.CTkButton(
            db_btns, text="Probar conexión MariaDB", fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=self._test_db_connection,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            db_btns, text="Crear / Verificar Tablas", fg_color="#7C3AED", hover_color="#6D28D9",
            command=self._create_control_tables,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            db_btns, text="Guardar y Aplicar", fg_color=SUCCESS, hover_color="#059669",
            command=self._save_all_settings,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            db_btns, text="Recargar configuración", fg_color=BG_CARD, hover_color="#293548",
            command=self._reload_settings_from_env,
        ).pack(side="left")

        self._db_test_lbl = ctk.CTkLabel(
            db_card, text="",
            font=ctk.CTkFont(family="Consolas", size=11), text_color=TEXT_MUTED
        )
        self._db_test_lbl.pack(anchor="w", padx=16, pady=(2, 10))

        # ---- Card 3: Motor Autónomo y Worker ----
        wk_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        wk_card.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            wk_card, text="Motor Autónomo y Parámetros del Worker",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", padx=16, pady=(14, 6))

        wk_grid = ctk.CTkFrame(wk_card, fg_color="transparent")
        wk_grid.pack(fill="x", padx=8)
        wk_grid.grid_columnconfigure((0, 1, 2), weight=1)

        self._cfg_worker_id = self._make_field(wk_grid, 0, 0, "Worker ID", self.settings.worker_id)
        self._cfg_poll = self._make_field(wk_grid, 0, 1, "Intervalo de ciclo (s)", str(self.settings.poll_interval_sec))
        self._cfg_batch = self._make_field(wk_grid, 0, 2, "Tamaño de lote", str(self.settings.batch_size))

        self._cfg_retries = self._make_field(wk_grid, 1, 0, "Reintentos máx.", str(self.settings.max_retries))
        self._cfg_bo_base = self._make_field(wk_grid, 1, 1, "Backoff base (s)", str(self.settings.backoff_base_sec))
        self._cfg_bo_max = self._make_field(wk_grid, 1, 2, "Backoff máx. (s)", str(self.settings.backoff_max_sec))

        self._cfg_allowed = self._make_field(
            wk_grid, 2, 0, "Filtro sucursales (coma, vacío=todas)",
            ",".join(self.settings.allowed_branches), placeholder="ADN001,ADN002"
        )
        self._cfg_audit_int = self._make_field(
            wk_grid, 2, 1, "Auditoría profunda cada (s)", str(self.settings.deep_audit_interval_sec)
        )
        self._cfg_snap_path = self._make_field(
            wk_grid, 2, 2, "Ruta caché SQLite", str(self.settings.snapshot_db_path)
        )

        sw_row = ctk.CTkFrame(wk_card, fg_color="transparent")
        sw_row.pack(fill="x", padx=16, pady=(10, 14))
        self._cfg_sw_auto = ctk.CTkSwitch(sw_row, text="Modo Autónomo (sin triggers)", progress_color=ACCENT)
        self._cfg_sw_auto.pack(side="left", padx=(0, 18))
        if self.settings.autonomous_mode:
            self._cfg_sw_auto.select()
        self._cfg_sw_heal = ctk.CTkSwitch(sw_row, text="Auto-Sanación", progress_color=SUCCESS)
        self._cfg_sw_heal.pack(side="left", padx=(0, 18))
        if self.settings.auto_heal_enabled:
            self._cfg_sw_heal.select()
        self._cfg_sw_base = ctk.CTkSwitch(sw_row, text="Baseline silencioso", progress_color="#A855F7")
        self._cfg_sw_base.pack(side="left", padx=(0, 18))
        if self.settings.silent_baseline:
            self._cfg_sw_base.select()
        self._cfg_sw_dry = ctk.CTkSwitch(sw_row, text="Dry-Run (simulación)", progress_color=WARNING)
        self._cfg_sw_dry.pack(side="left")
        if self.settings.dry_run:
            self._cfg_sw_dry.select()

        # ---- Card 4: Logging y Diagnóstico ----
        lg_card = ctk.CTkFrame(
            f, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        lg_card.pack(fill="x", pady=(0, 14))
        ctk.CTkLabel(
            lg_card, text="Logging y Diagnóstico",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", padx=16, pady=(14, 6))

        lg_grid = ctk.CTkFrame(lg_card, fg_color="transparent")
        lg_grid.pack(fill="x", padx=8)
        lg_grid.grid_columnconfigure((0, 1, 2, 3), weight=1)

        self._cfg_log_dir = self._make_field(lg_grid, 0, 0, "Carpeta logs", str(self.settings.log_dir))
        lvl_wrap = ctk.CTkFrame(lg_grid, fg_color="transparent")
        lvl_wrap.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        ctk.CTkLabel(lvl_wrap, text="Nivel", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 3))
        self._cfg_log_level = ctk.CTkOptionMenu(
            lvl_wrap, values=["DEBUG", "INFO", "WARNING", "ERROR"],
            fg_color=INPUT_BG, button_color=BG_CARD, button_hover_color="#293548", height=34
        )
        self._cfg_log_level.set(self.settings.log_level)
        self._cfg_log_level.pack(fill="x")

        fmt_wrap = ctk.CTkFrame(lg_grid, fg_color="transparent")
        fmt_wrap.grid(row=0, column=2, sticky="ew", padx=8, pady=6)
        ctk.CTkLabel(fmt_wrap, text="Formato", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(anchor="w", pady=(0, 3))
        self._cfg_log_fmt = ctk.CTkOptionMenu(
            fmt_wrap, values=["json", "text"],
            fg_color=INPUT_BG, button_color=BG_CARD, button_hover_color="#293548", height=34
        )
        self._cfg_log_fmt.set(self.settings.log_format)
        self._cfg_log_fmt.pack(fill="x")

        self._cfg_log_backups = self._make_field(lg_grid, 0, 3, "Backups", str(self.settings.log_backup_count))

        bottom_bar = ctk.CTkFrame(lg_card, fg_color="transparent")
        bottom_bar.pack(fill="x", padx=16, pady=(8, 16))
        ctk.CTkButton(
            bottom_bar, text="Guardar Toda la Configuración", fg_color=SUCCESS, hover_color="#059669",
            height=38, command=self._save_all_settings,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            bottom_bar, text="Abrir carpeta Logs", fg_color=BG_CARD, hover_color="#293548",
            height=38, command=lambda: self._open_folder(self.settings.log_dir),
        ).pack(side="left")

    def _toggle_password_visibility(self) -> None:
        self._pw_visible = not self._pw_visible
        self._cfg_db_pass.configure(show="" if self._pw_visible else "*")
        self._pw_btn.configure(text="Ocult" if self._pw_visible else "Ver")

    def _collect_settings_from_form(self) -> Settings:
        allowed = [b.strip().upper() for b in self._cfg_allowed.get().split(",") if b.strip()]
        return Settings(
            db_host=self._cfg_db_host.get().strip() or "127.0.0.1",
            db_port=int(self._cfg_db_port.get().strip() or "3306"),
            db_user=self._cfg_db_user.get().strip(),
            db_password=self._cfg_db_pass.get(),
            db_source_schema=self._cfg_db_schema.get().strip() or "adn",
            db_charset=self._cfg_db_charset.get().strip() or "latin1",
            db_connect_timeout=int(self._cfg_db_cto.get().strip() or "10"),
            db_read_timeout=int(self._cfg_db_rto.get().strip() or "30"),
            db_write_timeout=int(self._cfg_db_wto.get().strip() or "30"),
            worker_id=self._cfg_worker_id.get().strip() or "adn-worker-01",
            poll_interval_sec=float(self._cfg_poll.get().strip() or "1.0"),
            batch_size=int(self._cfg_batch.get().strip() or "100"),
            max_retries=int(self._cfg_retries.get().strip() or "10"),
            backoff_base_sec=float(self._cfg_bo_base.get().strip() or "2.0"),
            backoff_max_sec=float(self._cfg_bo_max.get().strip() or "300.0"),
            dry_run=bool(self._cfg_sw_dry.get()),
            allowed_branches=allowed,
            autonomous_mode=bool(self._cfg_sw_auto.get()),
            snapshot_db_path=Path(self._cfg_snap_path.get().strip() or "data/adn_snapshots.sqlite"),
            deep_audit_interval_sec=int(self._cfg_audit_int.get().strip() or "900"),
            auto_heal_enabled=bool(self._cfg_sw_heal.get()),
            silent_baseline=bool(self._cfg_sw_base.get()),
            log_dir=Path(self._cfg_log_dir.get().strip() or "logs"),
            log_level=self._cfg_log_level.get().strip().upper() or "INFO",
            log_format=self._cfg_log_fmt.get().strip().lower() or "json",
            log_max_bytes=self.settings.log_max_bytes,
            log_backup_count=int(self._cfg_log_backups.get().strip() or "10"),
            service_name=self._cfg_svc_name.get().strip() or "ADNReplicationService",
            service_display_name=self._cfg_svc_display.get().strip() or "ADN Replication Sync Service",
        )

    def _save_all_settings(self) -> None:
        try:
            new_settings = self._collect_settings_from_form()
            saved_path = save_settings(new_settings)
            self.settings = new_settings
            self.snapshot_store = SnapshotStore(self.settings.snapshot_db_path)
            self._dash_conn_badge.configure(
                text=f"DB: {self.settings.db_host}:{self.settings.db_port}/{self.settings.db_source_schema}"
            )
            self._db_test_lbl.configure(
                text="✓ Configuración guardada y aplicada.", text_color=SUCCESS
            )
            self._refresh_dashboard()
        except Exception as exc:
            self._db_test_lbl.configure(text=f"✕ Error validando/guardando: {exc}", text_color=DANGER)
            messagebox.showerror("Guardar configuración", str(exc))

    def _reload_settings_from_env(self) -> None:
        try:
            from dotenv import load_dotenv
            if self.settings.env_path.exists():
                load_dotenv(self.settings.env_path, override=True)
        except Exception:
            pass
        self.settings = load_settings()
        self._set_entry(self._cfg_db_host, self.settings.db_host)
        self._set_entry(self._cfg_db_port, str(self.settings.db_port))
        self._set_entry(self._cfg_db_schema, self.settings.db_source_schema)
        self._set_entry(self._cfg_db_user, self.settings.db_user)
        self._set_entry(self._cfg_db_pass, self.settings.db_password)
        self._cfg_db_charset.set(self.settings.db_charset)
        self._set_entry(self._cfg_db_cto, str(self.settings.db_connect_timeout))
        self._set_entry(self._cfg_db_rto, str(self.settings.db_read_timeout))
        self._set_entry(self._cfg_db_wto, str(self.settings.db_write_timeout))
        self._set_entry(self._cfg_worker_id, self.settings.worker_id)
        self._set_entry(self._cfg_poll, str(self.settings.poll_interval_sec))
        self._set_entry(self._cfg_batch, str(self.settings.batch_size))
        self._set_entry(self._cfg_retries, str(self.settings.max_retries))
        self._set_entry(self._cfg_bo_base, str(self.settings.backoff_base_sec))
        self._set_entry(self._cfg_bo_max, str(self.settings.backoff_max_sec))
        self._set_entry(self._cfg_allowed, ",".join(self.settings.allowed_branches))
        self._set_entry(self._cfg_audit_int, str(self.settings.deep_audit_interval_sec))
        self._set_entry(self._cfg_snap_path, str(self.settings.snapshot_db_path))
        self._set_entry(self._cfg_log_dir, str(self.settings.log_dir))
        self._cfg_log_level.set(self.settings.log_level)
        self._cfg_log_fmt.set(self.settings.log_format)
        self._set_entry(self._cfg_log_backups, str(self.settings.log_backup_count))
        self._set_entry(self._cfg_svc_name, self.settings.service_name)
        self._set_entry(self._cfg_svc_display, self.settings.service_display_name)
        self._db_test_lbl.configure(text="↻ Configuración recargada.", text_color=ACCENT)

    @staticmethod
    def _set_entry(entry: ctk.CTkEntry, value: str) -> None:
        entry.delete(0, tk.END)
        entry.insert(0, value)

    def _check_updates_async(self, manual: bool = False) -> None:
        if manual:
            self._set_progress(0.15, "Consultando última versión en GitHub Releases...", ACCENT)

        def _job() -> None:
            info, err = check_for_updates()

            def _apply() -> None:
                if err:
                    if manual:
                        self._set_progress(0.0, err, WARNING)
                        messagebox.showwarning("Actualizaciones", err)
                    return
                if info is None:
                    return
                self._available_update = info
                if info.has_update:
                    self._update_pill_btn.configure(text=f"↑ Update v{info.latest_version}")
                    if not self._sidebar_collapsed:
                        self._update_pill_btn.pack(fill="x", padx=12, pady=(0, 8), before=self._sidebar_status)
                    self._set_progress(
                        1.0,
                        f"Nueva versión disponible: v{info.latest_version} (actual v{info.current_version})",
                        SUCCESS,
                    )
                    if manual:
                        self._prompt_install_update()
                else:
                    if manual:
                        self._set_progress(1.0, f"Estás en la última versión (v{info.current_version}).", SUCCESS)
                        messagebox.showinfo(
                            "Actualizaciones",
                            f"Tienes instalada la versión más reciente (v{info.current_version}).",
                        )

            self.after(0, _apply)

        threading.Thread(target=_job, daemon=True).start()

    @staticmethod
    def _insert_markdown_inline(tb: Any, text: str) -> None:
        """Inserta texto con formato Markdown inline (**negrita**, *cursiva*, `código`)."""
        pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)")
        pos = 0
        for match in pattern.finditer(text):
            if match.start() > pos:
                tb.insert(tk.END, text[pos : match.start()], "md_body")
            token = match.group(0)
            if token.startswith("**") and token.endswith("**"):
                tb.insert(tk.END, token[2:-2], "md_bold")
            elif token.startswith("`") and token.endswith("`"):
                tb.insert(tk.END, f" {token[1:-1]} ", "md_code")
            elif token.startswith("*") and token.endswith("*"):
                tb.insert(tk.END, token[1:-1], "md_italic")
            pos = match.end()
        if pos < len(text):
            tb.insert(tk.END, text[pos:], "md_body")

    def _render_markdown_textbox(self, textbox: ctk.CTkTextbox, md_text: str) -> None:
        """Renderiza Markdown básico (títulos, listas, negrita, cursiva, código) en un CTkTextbox."""
        tb = textbox._textbox  # widget Tkinter subyacente para tags enriquecidos
        tb.configure(state="normal")
        tb.delete("1.0", tk.END)

        tb.tag_configure("md_h1", font=("Segoe UI", 15, "bold"), foreground=ACCENT, spacing1=8, spacing3=4)
        tb.tag_configure("md_h2", font=("Segoe UI", 13, "bold"), foreground=ACCENT, spacing1=8, spacing3=3)
        tb.tag_configure("md_h3", font=("Segoe UI", 11, "bold"), foreground="#C084FC", spacing1=6, spacing3=2)
        tb.tag_configure("md_body", font=("Segoe UI", 11), foreground=TEXT_LIGHT, spacing3=2)
        tb.tag_configure("md_bold", font=("Segoe UI", 11, "bold"), foreground="#FFFFFF")
        tb.tag_configure("md_italic", font=("Segoe UI", 11, "italic"), foreground="#CBD5E1")
        tb.tag_configure("md_code", font=("Consolas", 10), foreground="#38BDF8", background="#1E293B")
        tb.tag_configure("md_bullet", font=("Segoe UI", 11, "bold"), foreground=SUCCESS)
        tb.tag_configure("md_hr", font=("Segoe UI", 6), foreground=BORDER_SUBTLE)

        for raw_line in (md_text or "Sin notas de versión.").splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()
            if not stripped:
                tb.insert(tk.END, "\n")
                continue
            if stripped.startswith("### "):
                tb.insert(tk.END, stripped[4:] + "\n", "md_h3")
            elif stripped.startswith("## "):
                tb.insert(tk.END, stripped[3:] + "\n", "md_h2")
            elif stripped.startswith("# "):
                tb.insert(tk.END, stripped[2:] + "\n", "md_h1")
            elif stripped in ("---", "***"):
                tb.insert(tk.END, "─" * 52 + "\n", "md_hr")
            elif stripped.startswith("- ") or stripped.startswith("* "):
                tb.insert(tk.END, "  •  ", "md_bullet")
                self._insert_markdown_inline(tb, stripped[2:])
                tb.insert(tk.END, "\n")
            else:
                self._insert_markdown_inline(tb, line)
                tb.insert(tk.END, "\n")

        tb.configure(state="disabled")

    def _prompt_install_update(self) -> None:
        info = self._available_update
        if not info or not info.has_update:
            self._check_updates_async(manual=True)
            return

        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Actualización disponible — v{info.latest_version}")
        dlg.geometry("640x480")
        dlg.minsize(520, 380)
        dlg.configure(fg_color=BG_DARK)
        dlg.grab_set()

        card = ctk.CTkFrame(
            dlg, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=12
        )
        card.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkFrame(card, height=3, fg_color=SUCCESS, corner_radius=2).pack(fill="x", padx=14, pady=(0, 10))

        hdr = ctk.CTkFrame(card, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(0, 6))
        ctk.CTkLabel(
            hdr,
            text=f"Nueva versión disponible: v{info.latest_version}",
            font=ctk.CTkFont(size=19, weight="bold"),
            text_color=TEXT_LIGHT,
        ).pack(side="left")
        ctk.CTkLabel(
            hdr,
            text=f"v{info.current_version} → v{info.latest_version}",
            font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
            fg_color=BG_CARD,
            text_color=SUCCESS,
            corner_radius=6,
            padx=10,
            pady=4,
        ).pack(side="right")

        size_mb = f" ({info.asset_size / (1024 * 1024):.1f} MB)" if info.asset_size else ""
        meta = f"Archivo: {info.asset_name}{size_mb}" if info.asset_name else "Disponible en GitHub Releases"
        ctk.CTkLabel(
            card, text=meta, font=ctk.CTkFont(size=11), text_color=TEXT_MUTED
        ).pack(anchor="w", padx=16, pady=(0, 10))

        notes_box = ctk.CTkTextbox(
            card,
            fg_color="#060B16",
            border_width=1,
            border_color=BORDER_SUBTLE,
            corner_radius=8,
            wrap="word",
        )
        notes_box.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self._render_markdown_textbox(notes_box, info.release_notes)

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 14))

        def _open_web() -> None:
            import webbrowser
            webbrowser.open(info.release_url)

        def _start_download() -> None:
            dlg.destroy()
            def _dl() -> None:
                try:
                    path = download_update_asset(
                        info,
                        progress_cb=lambda pct, msg: self._set_progress(pct, msg, ACCENT),
                    )
                    self.after(0, lambda: launch_downloaded_installer(path))
                except Exception as exc:
                    self._set_progress(0.0, f"Error descargando actualización: {exc}", DANGER)
                    self.after(0, lambda: messagebox.showerror("Actualización", str(exc)))
            threading.Thread(target=_dl, daemon=True).start()

        if info.asset_url:
            ctk.CTkButton(
                btn_row,
                text="Descargar e instalar ahora",
                fg_color=SUCCESS,
                hover_color="#059669",
                height=36,
                corner_radius=8,
                command=_start_download,
            ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            btn_row,
            text="Ver en GitHub",
            fg_color=BG_CARD,
            hover_color="#293548",
            height=36,
            corner_radius=8,
            command=_open_web,
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            btn_row,
            text="Más tarde",
            fg_color="transparent",
            border_width=1,
            border_color=BORDER_SUBTLE,
            hover_color=BG_CARD,
            height=36,
            corner_radius=8,
            command=dlg.destroy,
        ).pack(side="left")

    def _open_app_folder(self) -> None:
        self._open_folder(get_app_base_dir())

    @staticmethod
    def _open_folder(path: Path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:
            messagebox.showerror("Abrir carpeta", str(exc))

    def _push_db_flag(self, clave: str, enabled: int | bool) -> None:
        val = "1" if enabled else "0"
        try:
            conn = connect_mariadb(self.settings, autocommit=True)
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO adn_sync_config (CLAVE, VALOR) VALUES (%s, %s) "
                    "ON DUPLICATE KEY UPDATE VALOR = VALUES(VALOR)",
                    (clave, val),
                )
            conn.close()
            self._dash_msg.configure(text=f"Flag {clave} actualizado a {val}.", text_color=SUCCESS)
        except Exception as exc:
            self._dash_msg.configure(text=f"No se pudo actualizar {clave}: {exc}", text_color=DANGER)

    # ------------------------------------------------------------------
    # Actions & Data Refresh
    # ------------------------------------------------------------------
    def _svc_action(self, fn: Any, label: str) -> None:
        svc_name = self.settings.service_name
        svc_display = self.settings.service_display_name
        if hasattr(self, "_cfg_svc_name"):
            svc_name = self._cfg_svc_name.get().strip() or svc_name
        if hasattr(self, "_cfg_svc_display"):
            svc_display = self._cfg_svc_display.get().strip() or svc_display

        if fn is install_service:
            ok, out = fn(svc_name, svc_display)
        else:
            ok, out = fn(svc_name)

        if ok:
            messagebox.showinfo("Servicio Windows", f"{label}: OK\n{out}")
        else:
            messagebox.showerror(
                "Servicio Windows",
                f"{label} falló (ejecute la app como Administrador si instala/inicia servicios):\n{out}",
            )
        self._refresh_dashboard()

    def _create_control_tables(self) -> None:
        try:
            candidate = (
                self._collect_settings_from_form()
                if hasattr(self, "_cfg_db_host")
                else self.settings
            )
            ok, msg, status_map = ensure_control_tables(candidate)
            detail = "\n".join(
                f"{'✓' if exists else '✕'} {name}" for name, exists in status_map.items()
            )
            if ok:
                if hasattr(self, "_db_test_lbl"):
                    self._db_test_lbl.configure(text=f"✓ {msg}", text_color=SUCCESS)
                messagebox.showinfo("Tablas de Control", f"{msg}\n\n{detail}")
            else:
                if hasattr(self, "_db_test_lbl"):
                    self._db_test_lbl.configure(text=f"✕ {msg}", text_color=DANGER)
                messagebox.showerror("Tablas de Control", f"{msg}\n\n{detail}")
            self._refresh_dashboard()
        except Exception as exc:
            if hasattr(self, "_db_test_lbl"):
                self._db_test_lbl.configure(text=f"✕ Error: {exc}", text_color=DANGER)
            messagebox.showerror("Tablas de Control", str(exc))

    def _test_db_connection(self) -> None:
        try:
            candidate = self._collect_settings_from_form()
            conn = connect_mariadb(candidate)
            with conn.cursor() as cur:
                cur.execute("SELECT VERSION() AS v, DATABASE() AS d")
                row = cur.fetchone()
                cur.execute("SHOW TABLES")
                tcount = len(cur.fetchall())
            conn.close()
            msg = f"✓ Conectado a MariaDB {row['v']} | esquema={row['d']} | {tcount} tablas"
            self._db_test_lbl.configure(text=msg, text_color=SUCCESS)
            messagebox.showinfo("Conexión OK", msg)
        except Exception as exc:
            self._db_test_lbl.configure(text=f"✕ Error de conexión: {exc}", text_color=DANGER)
            messagebox.showerror("Error de conexión", str(exc))

    def _start_embedded_worker(self) -> None:
        if self._embedded_thread and self._embedded_thread.is_alive():
            return
        self._embedded_stop.clear()
        self._embedded_worker = ReplicationWorker(
            self.settings, logger=self.logger, stop_event=self._embedded_stop
        )
        self._embedded_thread = threading.Thread(
            target=self._embedded_worker.run_forever, daemon=True
        )
        self._embedded_thread.start()
        self._dash_msg.configure(text="Worker local iniciado en segundo plano.", text_color=SUCCESS)
        self._refresh_dashboard()

    def _stop_embedded_worker(self) -> None:
        self._embedded_stop.set()
        self._dash_msg.configure(text="Deteniendo worker local...", text_color=WARNING)
        self._refresh_dashboard()

    def _open_kpi_drilldown(self, kind: str) -> None:
        """Abre un modal interactivo para inspeccionar pendientes, errores o cuarentena DELETE."""
        titles = {
            "pending": ("Eventos Pendientes en Cola", WARNING),
            "errors": ("Errores Abiertos por Sucursal", DANGER),
            "quarantine": ("Eliminaciones en Cuarentena (DELETE)", "#A855F7"),
        }
        title, color = titles[kind]

        dlg = ctk.CTkToplevel(self)
        dlg.title(title)
        dlg.geometry("980x620")
        dlg.minsize(780, 480)
        dlg.configure(fg_color=BG_DARK)
        dlg.grab_set()

        hdr = ctk.CTkFrame(dlg, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(14, 8))
        ctk.CTkLabel(hdr, text=title, font=ctk.CTkFont(size=20, weight="bold"), text_color=color).pack(side="left")

        if kind == "pending":
            cols = ("id", "tabla", "op", "estado", "pk", "fecha")
            headers = {
                "id": ("Evento", 70), "tabla": ("Tabla", 150), "op": ("Op", 45),
                "estado": ("Estado Global", 115), "pk": ("Clave (PK JSON)", 340), "fecha": ("Creado", 160),
            }
        elif kind == "errors":
            cols = ("id", "suc", "tabla", "estado", "intentos", "codigo", "msg")
            headers = {
                "id": ("Evento", 65), "suc": ("Sucursal", 80), "tabla": ("Tabla", 130),
                "estado": ("Estado", 95), "intentos": ("Intentos", 68),
                "codigo": ("Código", 68), "msg": ("Último Error", 380),
            }
        else:
            cols = ("audit", "tabla", "estado", "pk", "usuario", "fecha")
            headers = {
                "audit": ("Audit ID", 75), "tabla": ("Tabla", 150), "estado": ("Revisión", 145),
                "pk": ("Clave (PK JSON)", 300), "usuario": ("Origen", 120), "fecha": ("Fecha", 150),
            }

        tree_frame = ctk.CTkFrame(dlg, fg_color="transparent")
        tree_frame.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        tree = ttk.Treeview(tree_frame, columns=cols, show="headings", style="Tech.Treeview", height=12)
        for c, (t, w) in headers.items():
            tree.heading(c, text=t)
            tree.column(c, width=w, anchor="w")
        tree.pack(fill="both", expand=True)

        detail_box = ctk.CTkTextbox(
            dlg, height=110, fg_color="#060B16", text_color="#E2E8F0",
            font=ctk.CTkFont(family="Consolas", size=11), wrap="word"
        )
        detail_box.pack(fill="x", padx=16, pady=(0, 10))
        detail_box.insert("1.0", "Selecciona una fila para ver el detalle completo aquí.")
        detail_box.configure(state="disabled")

        rows_cache: Dict[str, str] = {}

        def _on_select(_evt: Any) -> None:
            sel = tree.selection()
            if not sel:
                return
            txt = rows_cache.get(sel[0], "")
            detail_box.configure(state="normal")
            detail_box.delete("1.0", tk.END)
            detail_box.insert("1.0", txt)
            detail_box.configure(state="disabled")

        tree.bind("<<TreeviewSelect>>", _on_select)

        def _load() -> None:
            for item in tree.get_children():
                tree.delete(item)
            rows_cache.clear()
            try:
                conn = connect_mariadb(self.settings)
                with conn.cursor() as cur:
                    if kind == "pending":
                        cur.execute(
                            "SELECT EVENTO_ID, TABLA, OPERACION, ESTADO_GLOBAL, PK_JSON, CREATED_AT "
                            "FROM adn_sync_outbox WHERE ESTADO_GLOBAL IN ('PENDIENTE','PARCIAL') "
                            "ORDER BY EVENTO_ID DESC LIMIT 200"
                        )
                        for r in cur.fetchall():
                            iid = tree.insert("", "end", values=(
                                r["EVENTO_ID"], r["TABLA"], r["OPERACION"],
                                r["ESTADO_GLOBAL"], r["PK_JSON"], r["CREATED_AT"]
                            ))
                            rows_cache[iid] = (
                                f"Evento #{r['EVENTO_ID']} | Tabla: {r['TABLA']} | Op: {r['OPERACION']} | Estado: {r['ESTADO_GLOBAL']}\n"
                                f"Fecha: {r['CREATED_AT']}\nPK JSON: {r['PK_JSON']}"
                            )
                    elif kind == "errors":
                        cur.execute(
                            """
                            SELECT e.EVENTO_ID, e.SUC_CODIGO, o.TABLA, e.ESTADO, e.INTENTOS,
                                   e.LAST_ERROR_CODE, e.LAST_ERROR_MSG, o.PK_JSON, e.NEXT_RETRY_AT
                            FROM adn_sync_estado_sucursal e
                            INNER JOIN adn_sync_outbox o ON o.EVENTO_ID = e.EVENTO_ID
                            WHERE e.ESTADO IN ('ERROR','ERROR_FATAL')
                            ORDER BY e.UPDATED_AT DESC LIMIT 200
                            """
                        )
                        for r in cur.fetchall():
                            short_msg = (r["LAST_ERROR_MSG"] or "").replace("\n", " ")[:120]
                            iid = tree.insert("", "end", values=(
                                r["EVENTO_ID"], r["SUC_CODIGO"], r["TABLA"], r["ESTADO"],
                                r["INTENTOS"], r["LAST_ERROR_CODE"] or "-", short_msg
                            ))
                            rows_cache[iid] = (
                                f"Evento #{r['EVENTO_ID']} | Sucursal: {r['SUC_CODIGO']} | Tabla: {r['TABLA']}\n"
                                f"Estado: {r['ESTADO']} | Intentos: {r['INTENTOS']} | Próximo reintento: {r['NEXT_RETRY_AT']}\n"
                                f"PK JSON: {r['PK_JSON']}\n\nError completo:\n{r['LAST_ERROR_MSG'] or '(sin detalle)'}"
                            )
                    else:
                        cur.execute(
                            "SELECT AUDIT_ID, EVENTO_ID, TABLA, ESTADO_REVISION, PK_JSON, ORIGEN_USUARIO, CREATED_AT, NOTAS_REVISION "
                            "FROM adn_sync_delete_audit WHERE ESTADO_REVISION = 'PENDIENTE' "
                            "ORDER BY AUDIT_ID DESC LIMIT 200"
                        )
                        for r in cur.fetchall():
                            iid = tree.insert("", "end", values=(
                                r["AUDIT_ID"], r["TABLA"], r["ESTADO_REVISION"],
                                r["PK_JSON"], r["ORIGEN_USUARIO"], r["CREATED_AT"]
                            ))
                            rows_cache[iid] = (
                                f"Audit #{r['AUDIT_ID']} (Evento #{r['EVENTO_ID']}) | Tabla: {r['TABLA']}\n"
                                f"Origen: {r['ORIGEN_USUARIO']} | Fecha: {r['CREATED_AT']}\n"
                                f"PK JSON: {r['PK_JSON']}\nNotas: {r['NOTAS_REVISION'] or '-'}"
                            )
                conn.close()
                if not rows_cache:
                    detail_box.configure(state="normal")
                    detail_box.delete("1.0", tk.END)
                    detail_box.insert("1.0", "✓ No hay registros en esta categoría en este momento.")
                    detail_box.configure(state="disabled")
            except Exception as exc:
                messagebox.showerror(title, str(exc), parent=dlg)

        bar = ctk.CTkFrame(dlg, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(bar, text="↻ Refrescar", width=100, fg_color=BG_CARD, command=_load).pack(side="left", padx=(0, 8))

        if kind == "errors":
            def _retry_selected() -> None:
                sel = tree.selection()
                if not sel:
                    return
                vals = tree.item(sel[0])["values"]
                eid, suc = vals[0], vals[1]
                conn = connect_mariadb(self.settings, autocommit=True)
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE adn_sync_estado_sucursal SET ESTADO='PENDIENTE', NEXT_RETRY_AT=NULL WHERE EVENTO_ID=%s AND SUC_CODIGO=%s",
                        (eid, suc),
                    )
                conn.close()
                _load()
                self._refresh_dashboard()

            def _retry_all() -> None:
                conn = connect_mariadb(self.settings, autocommit=True)
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE adn_sync_estado_sucursal SET ESTADO='PENDIENTE', NEXT_RETRY_AT=NULL WHERE ESTADO IN ('ERROR','ERROR_FATAL')"
                    )
                conn.close()
                _load()
                self._refresh_dashboard()

            ctk.CTkButton(bar, text="Reintentar seleccionado", fg_color=WARNING, text_color="#111", command=_retry_selected).pack(side="left", padx=(0, 8))
            ctk.CTkButton(bar, text="Reintentar todos", fg_color=ACCENT, hover_color=ACCENT_HOVER, command=_retry_all).pack(side="left", padx=(0, 8))

        elif kind == "quarantine":
            def _resolve_q(new_state: str) -> None:
                sel = tree.selection()
                if not sel:
                    return
                aid = tree.item(sel[0])["values"][0]
                conn = connect_mariadb(self.settings, autocommit=True)
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE adn_sync_delete_audit SET ESTADO_REVISION=%s, REVISADO_POR='GUI', REVISADO_AT=NOW() WHERE AUDIT_ID=%s",
                        (new_state, aid),
                    )
                conn.close()
                _load()
                self._refresh_dashboard()

            ctk.CTkButton(bar, text="Aprobar Baja Lógica", fg_color=SUCCESS, command=lambda: _resolve_q("APROBADO_BAJA_LOGICA")).pack(side="left", padx=(0, 8))
            ctk.CTkButton(bar, text="Descartar DELETE", fg_color=BG_CARD, command=lambda: _resolve_q("DESCARTADO")).pack(side="left", padx=(0, 8))

        ctk.CTkButton(bar, text="Cerrar", width=90, fg_color=BG_CARD, command=dlg.destroy).pack(side="right")
        _load()

    def _refresh_dashboard(self) -> None:
        svc = query_service_status(self.settings.service_name)
        svc_labels = {
            "RUNNING": "EN EJECUCIÓN",
            "STOPPED": "DETENIDO",
            "PAUSED": "PAUSADO",
            "NOT_INSTALLED": "NO INSTALADO",
            "START_PENDING": "INICIANDO...",
            "STOP_PENDING": "DETENIENDO...",
        }
        svc_text = svc_labels.get(svc, svc)
        self._kpi_labels["service"].configure(text=svc_text)
        svc_color = SUCCESS if svc == "RUNNING" else (WARNING if "PENDING" in svc else TEXT_MUTED)
        self._sidebar_status.configure(
            text="●" if getattr(self, "_sidebar_collapsed", False) else f"● Servicio: {svc_text}",
            text_color=svc_color,
        )
        if hasattr(self, "_svc_badge"):
            self._svc_badge.configure(text=svc_text, text_color=svc_color)

        # Actualizar tarjeta de actividad reciente en el Dashboard
        if hasattr(self, "_dash_feed_box"):
            recent = get_recent_logs(16)
            if not recent:
                recent = read_service_log_tail(self.settings.log_dir, "adn_service.log", limit=12)
            clean_feed = [ln for ln in recent if "SQL>" not in ln][-8:]
            feed_text = "\n".join(clean_feed) if clean_feed else "Sin eventos recientes registrados."
            self._dash_feed_box.configure(state="normal")
            self._dash_feed_box.delete("1.0", tk.END)
            self._dash_feed_box.insert("1.0", feed_text)
            self._dash_feed_box.see(tk.END)
            self._dash_feed_box.configure(state="disabled")

        emb_running = bool(self._embedded_thread and self._embedded_thread.is_alive())
        self._kpi_labels["embedded"].configure(
            text="ACTIVO" if emb_running else "DETENIDO",
            text_color=SUCCESS if emb_running else TEXT_MUTED,
        )

        self._dash_conn_badge.configure(
            text=f"DB: {self.settings.db_host}:{self.settings.db_port}/{self.settings.db_source_schema}"
        )
        if hasattr(self, "_dash_dry_badge"):
            if self.settings.dry_run:
                self._dash_dry_badge.pack(side="right")
            else:
                self._dash_dry_badge.pack_forget()
        mode_txt = "AUTÓNOMO" if self.settings.autonomous_mode else "TRIGGERS"
        dry_txt = "  |  DRY-RUN ACTIVO" if self.settings.dry_run else ""

        try:
            conn = connect_mariadb(self.settings)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS c FROM adn_sucursales_sync WHERE ACTIVO = 1 AND PAUSADO_MANUAL = 0"
                )
                self._kpi_labels["branches_active"].configure(text=str(cur.fetchone()["c"]))

                cur.execute(
                    "SELECT COUNT(*) AS c FROM adn_sync_outbox WHERE ESTADO_GLOBAL IN ('PENDIENTE','PARCIAL')"
                )
                self._kpi_labels["pending"].configure(text=str(cur.fetchone()["c"]))

                cur.execute(
                    "SELECT COUNT(*) AS c FROM adn_sync_estado_sucursal WHERE ESTADO IN ('ERROR','ERROR_FATAL')"
                )
                self._kpi_labels["errors"].configure(text=str(cur.fetchone()["c"]))

                cur.execute(
                    "SELECT COUNT(*) AS c FROM adn_sync_delete_audit WHERE ESTADO_REVISION = 'PENDIENTE'"
                )
                self._kpi_labels["quarantine"].configure(text=str(cur.fetchone()["c"]))

                cur.execute("SELECT CLAVE, VALOR FROM adn_sync_config")
                cfg = {r["CLAVE"]: r["VALOR"] for r in cur.fetchall()}
                if cfg.get("SYNC_ENABLED", "1") == "1":
                    self._sw_sync_enabled.select()
                else:
                    self._sw_sync_enabled.deselect()
                if cfg.get("PROPAGAR_UPDATE", "1") == "1":
                    self._sw_prop_update.select()
                else:
                    self._sw_prop_update.deselect()
                if cfg.get("AUTO_HEAL_ENABLED", "1") == "1":
                    self._sw_auto_heal.select()
                else:
                    self._sw_auto_heal.deselect()
                if cfg.get("SINCRO_EXTERNAL_ENABLED", "0") == "1":
                    self._sw_sincro_ext.select()
                else:
                    self._sw_sincro_ext.deselect()

                hb = cfg.get("HEARTBEAT_WORKER") or "sin reporte"
                db_users_txt = ""
                try:
                    cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN ('Threads_connected','Threads_running')")
                    st_rows = {r["Variable_name"]: r["Value"] for r in cur.fetchall()}
                    db_users_txt = (
                        f"  |  Conexiones BD: {st_rows.get('Threads_connected', '?')} "
                        f"(activos: {st_rows.get('Threads_running', '?')})"
                    )
                except Exception:
                    db_users_txt = ""
                self._dash_meta.configure(
                    text=f"Modo: {mode_txt}{dry_txt}  |  Heartbeat: {hb}{db_users_txt}  |  Lote: {self.settings.batch_size}"
                )
                self._dash_msg.configure(text="", text_color=TEXT_MUTED)
            conn.close()
        except Exception as exc:
            self._dash_meta.configure(text=f"Modo: {mode_txt}{dry_txt}")
            self._dash_msg.configure(text=f"BD no disponible: {exc}", text_color=DANGER)

    def _refresh_branches(self) -> None:
        for i in self._branches_tree.get_children():
            self._branches_tree.delete(i)
        try:
            conn = connect_mariadb(self.settings)
            tbl_summary: Dict[str, str] = {}
            try:
                tbl_summary = get_branch_table_summary(conn)
            except Exception:
                tbl_summary = {}
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM adn_sucursales_sync ORDER BY PRIORIDAD ASC, SUC_CODIGO ASC")
                for r in cur.fetchall():
                    code_up = str(r["SUC_CODIGO"]).upper()
                    self._branches_tree.insert(
                        "", "end",
                        values=(
                            r["SUC_CODIGO"],
                            r["SCHEMA_DESTINO"],
                            tbl_summary.get(code_up, "sin configurar"),
                            "SI" if r["ACTIVO"] else "NO",
                            "SI" if r["PAUSADO_MANUAL"] else "NO",
                            "SI" if r["MODO_PILOTO"] else "NO",
                            "SI" if r["BLOQUEAR_UPDATE"] else "NO",
                            r["ULTIMO_EVENTO_OK"] or "-",
                            (r["ULTIMO_ERROR"] or "")[:80],
                        ),
                    )
            conn.close()
        except Exception as exc:
            messagebox.showerror("Sucursales", str(exc))

    def _open_new_branch_dialog(self) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("Nueva Sucursal")
        dlg.geometry("420x290")
        dlg.configure(fg_color=BG_DARK)
        dlg.grab_set()

        ctk.CTkLabel(
            dlg, text="Registrar Nueva Sucursal",
            font=ctk.CTkFont(size=18, weight="bold"), text_color=TEXT_LIGHT
        ).pack(anchor="w", padx=18, pady=(16, 10))

        form = ctk.CTkFrame(dlg, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=10)
        form.pack(fill="x", padx=18, pady=(0, 12))
        form.grid_columnconfigure(0, weight=1)
        e_code = self._make_field(form, 0, 0, "Código (ej. ADN004)", placeholder="ADN004")
        e_schema = self._make_field(form, 1, 0, "Schema destino en MariaDB (ej. adn004)", placeholder="adn004")
        e_desc = self._make_field(form, 2, 0, "Descripción", placeholder="Sucursal 004")

        def _create() -> None:
            code = e_code.get().strip().upper()
            schema = e_schema.get().strip() or code.lower()
            desc = e_desc.get().strip() or f"Sucursal {code}"
            if not code:
                messagebox.showwarning("Sucursal", "Ingresa un código de sucursal.", parent=dlg)
                return
            try:
                conn = connect_mariadb(self.settings, autocommit=True)
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO adn_sucursales_sync
                          (SUC_CODIGO, SCHEMA_DESTINO, DESCRIPCION, ACTIVO, MODO_PILOTO, PAUSADO_MANUAL, PRIORIDAD)
                        VALUES (%s, %s, %s, 1, 0, 0, 100)
                        """,
                        (code, schema, desc),
                    )
                conn.close()
                dlg.destroy()
                self._refresh_branches()
                self._open_branch_tables_dialog(suc_codigo=code)
            except Exception as exc:
                messagebox.showerror("Nueva Sucursal", str(exc), parent=dlg)

        ctk.CTkButton(
            dlg, text="Crear y Configurar Tablas", fg_color=SUCCESS, hover_color="#059669",
            height=36, command=_create
        ).pack(padx=18, fill="x")

    def _open_branch_tables_dialog(self, suc_codigo: Optional[str] = None) -> None:
        code = suc_codigo or self._selected_branch_code()
        if not code:
            messagebox.showinfo("Sucursales", "Selecciona primero una sucursal en la lista.")
            return

        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Configurar Tablas y Herencia FK — {code}")
        dlg.geometry("920x620")
        dlg.minsize(780, 500)
        dlg.configure(fg_color=BG_DARK)
        dlg.grab_set()

        ctk.CTkLabel(
            dlg,
            text=f"Tablas a Replicar para {code}",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=TEXT_LIGHT,
        ).pack(anchor="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(
            dlg,
            text=f"Origen maestro: '{self.settings.db_source_schema}'  ·  Selecciona las tablas y decide qué herencia FK transmitir a {code}.",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
        ).pack(anchor="w", padx=16, pady=(0, 10))

        split = ctk.CTkFrame(dlg, fg_color="transparent")
        split.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        split.grid_columnconfigure((0, 1), weight=1)
        split.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(split, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=10)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        left.grid_rowconfigure(2, weight=1)
        left.grid_columnconfigure(0, weight=1)

        lbl_sel = ctk.CTkLabel(left, text="Cargando tablas...", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_LIGHT)
        lbl_sel.grid(row=0, column=0, sticky="w", padx=12, pady=(10, 4))

        filt_row = ctk.CTkFrame(left, fg_color="transparent")
        filt_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        search_e = ctk.CTkEntry(filt_row, placeholder_text="Buscar tabla...", fg_color=INPUT_BG, height=28)
        search_e.pack(side="left", fill="x", expand=True, padx=(0, 6))

        tbl_scroll = ctk.CTkScrollableFrame(left, fg_color=INPUT_BG, corner_radius=8)
        tbl_scroll.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 10))

        right = ctk.CTkFrame(split, fg_color=BG_PANEL, border_width=1, border_color=BORDER_SUBTLE, corner_radius=10)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        right.grid_rowconfigure(2, weight=1)
        right.grid_columnconfigure(0, weight=1)

        lbl_fk = ctk.CTkLabel(right, text="Herencia FK detectada", font=ctk.CTkFont(size=12, weight="bold"), text_color="#C084FC")
        lbl_fk.grid(row=0, column=0, sticky="w", padx=12, pady=(10, 4))

        fk_btns = ctk.CTkFrame(right, fg_color="transparent")
        fk_btns.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))

        fk_scroll = ctk.CTkScrollableFrame(right, fg_color=INPUT_BG, corner_radius=8)
        fk_scroll.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 10))

        all_tables: List[str] = []
        tbl_vars: Dict[str, tk.BooleanVar] = {}
        fk_vars: Dict[str, tk.BooleanVar] = {}
        fk_details: List[Dict[str, Any]] = []

        def _upd_cnt() -> None:
            n = sum(1 for v in tbl_vars.values() if v.get())
            lbl_sel.configure(text=f"Tablas en origen ({len(all_tables)} · {n} seleccionadas)")

        def _render_tbls() -> None:
            for w in tbl_scroll.winfo_children():
                w.destroy()
            q = search_e.get().strip().lower()
            for t in all_tables:
                if q and q not in t.lower():
                    continue
                v = tbl_vars.setdefault(t, tk.BooleanVar(value=False))
                ctk.CTkCheckBox(
                    tbl_scroll, text=t, variable=v,
                    checkbox_width=17, checkbox_height=17,
                    font=ctk.CTkFont(family="Consolas", size=11),
                    fg_color=ACCENT, command=_upd_cnt,
                ).pack(anchor="w", padx=6, pady=2)
            _upd_cnt()

        def _preset(mode: str) -> None:
            masters = {m.name.lower() for m in MASTER_TABLES}
            q = search_e.get().strip().lower()
            for t in all_tables:
                v = tbl_vars.setdefault(t, tk.BooleanVar(value=False))
                if mode == "masters":
                    v.set(t.lower() in masters)
                elif mode == "all" and (not q or q in t.lower()):
                    v.set(True)
                elif mode == "none":
                    v.set(False)
            _upd_cnt()

        ctk.CTkButton(filt_row, text="12", width=36, height=28, fg_color=BG_CARD, command=lambda: _preset("masters")).pack(side="left", padx=(0, 3))
        ctk.CTkButton(filt_row, text="Todas", width=52, height=28, fg_color=BG_CARD, command=lambda: _preset("all")).pack(side="left", padx=(0, 3))
        ctk.CTkButton(filt_row, text="Ning.", width=50, height=28, fg_color=BG_CARD, command=lambda: _preset("none")).pack(side="left")
        search_e.bind("<KeyRelease>", lambda _e: _render_tbls())

        def _render_fk_items(details: List[Dict[str, Any]], prechecked: set[str]) -> None:
            nonlocal fk_details, fk_vars
            for w in fk_scroll.winfo_children():
                w.destroy()
            fk_details = details
            new_vars: Dict[str, tk.BooleanVar] = {}
            if not details:
                lbl_fk.configure(text="Herencia FK detectada (0 tablas padre)")
                ctk.CTkLabel(
                    fk_scroll, text="✓ Sin dependencias FK externas para la selección actual.",
                    font=ctk.CTkFont(size=11), text_color=SUCCESS, wraplength=360, justify="left"
                ).pack(anchor="w", padx=8, pady=8)
                fk_vars = new_vars
                return
            lbl_fk.configure(text=f"Herencia FK detectada ({len(details)} tablas padre)")
            for item in details:
                t = item["table"]
                refs = ", ".join(item["referenced_by"])
                init_val = (t.lower() in prechecked) if prechecked else True
                v = tk.BooleanVar(value=init_val)
                new_vars[t] = v
                row = ctk.CTkFrame(fk_scroll, fg_color="transparent")
                row.pack(fill="x", padx=6, pady=2)
                ctk.CTkCheckBox(
                    row, text=t, variable=v,
                    checkbox_width=17, checkbox_height=17,
                    font=ctk.CTkFont(family="Consolas", size=11, weight="bold"),
                    fg_color="#7C3AED",
                ).pack(anchor="w")
                ctk.CTkLabel(
                    row, text=f"   ↳ requerida por: {refs}",
                    font=ctk.CTkFont(size=10), text_color=TEXT_MUTED,
                    wraplength=340, justify="left"
                ).pack(anchor="w", padx=(18, 0))
            fk_vars = new_vars

        def _detect_fk() -> None:
            selected = [t for t, v in tbl_vars.items() if v.get()]
            if not selected:
                messagebox.showwarning("Herencia FK", "Selecciona al menos una tabla.", parent=dlg)
                return
            lbl_fk.configure(text="Escaneando herencia FK...")
            prev_checked = {t.lower() for t, v in fk_vars.items() if v.get()}

            def _job() -> None:
                try:
                    c = connect_mariadb(self.settings, schema=self.settings.db_source_schema, autocommit=True)
                    try:
                        det = discover_fk_dependencies_detail(c, self.settings.db_source_schema, selected)
                    finally:
                        c.close()
                    dlg.after(0, lambda: _render_fk_items(det, prev_checked))
                except Exception as exc:
                    dlg.after(0, lambda: messagebox.showerror("Herencia FK", str(exc), parent=dlg))
            threading.Thread(target=_job, daemon=True).start()

        ctk.CTkButton(fk_btns, text="Detectar herencia (FK)", height=28, fg_color="#7C3AED", hover_color="#6D28D9", command=_detect_fk).pack(side="left", padx=(0, 6))
        ctk.CTkButton(fk_btns, text="Incluir toda", width=84, height=28, fg_color=BG_CARD, command=lambda: [v.set(True) for v in fk_vars.values()]).pack(side="left", padx=(0, 4))
        ctk.CTkButton(fk_btns, text="Omitir toda", width=84, height=28, fg_color=BG_CARD, command=lambda: [v.set(False) for v in fk_vars.values()]).pack(side="left")

        def _save_cfg() -> None:
            selected = [t for t, v in tbl_vars.items() if v.get()]
            chosen_fk = [t for t, v in fk_vars.items() if v.get()]
            try:
                c = connect_mariadb(self.settings, autocommit=False)
                try:
                    cnt = save_branch_tables(c, code, selected, fk_details=fk_details, selected_fk_parents=chosen_fk)
                finally:
                    c.close()
                messagebox.showinfo(
                    "Configuración guardada",
                    f"Sucursal {code} actualizada: {cnt} tablas activas ({len(selected)} directas + {len(chosen_fk)} herencia FK).",
                    parent=dlg,
                )
                dlg.destroy()
                self._refresh_branches()
            except Exception as exc:
                messagebox.showerror("Guardar configuración", str(exc), parent=dlg)

        foot = ctk.CTkFrame(dlg, fg_color="transparent")
        foot.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(foot, text=f"Guardar configuración de {code}", fg_color=SUCCESS, hover_color="#059669", height=36, command=_save_cfg).pack(side="right", padx=(8, 0))
        ctk.CTkButton(foot, text="Cancelar", fg_color=BG_CARD, height=36, command=dlg.destroy).pack(side="right")

        # Carga inicial en segundo plano
        def _initial_load() -> None:
            nonlocal all_tables
            try:
                c = connect_mariadb(self.settings, schema=self.settings.db_source_schema, autocommit=True)
                try:
                    tables = list_schema_tables(c, self.settings.db_source_schema)
                    saved = []
                    try:
                        saved = get_branch_tables(c, code, only_active=True)
                    except Exception:
                        saved = []
                    saved_direct = {r.tabla.lower() for r in saved if not r.es_herencia_fk}
                    saved_fk = {r.tabla.lower() for r in saved if r.es_herencia_fk}
                    masters = {m.name.lower() for m in MASTER_TABLES}
                    init_selected = saved_direct if saved else masters
                    det = discover_fk_dependencies_detail(
                        c, self.settings.db_source_schema, [t for t in tables if t.lower() in init_selected]
                    ) if init_selected else []
                finally:
                    c.close()

                def _apply() -> None:
                    nonlocal all_tables
                    all_tables = tables
                    for t in tables:
                        tbl_vars[t] = tk.BooleanVar(value=(t.lower() in init_selected))
                    _render_tbls()
                    _render_fk_items(det, saved_fk)

                dlg.after(0, _apply)
            except Exception as exc:
                dlg.after(0, lambda: messagebox.showerror("Cargar tablas", str(exc), parent=dlg))

        threading.Thread(target=_initial_load, daemon=True).start()

    def _selected_branch_code(self) -> Optional[str]:
        sel = self._branches_tree.selection()
        if not sel:
            return None
        return str(self._branches_tree.item(sel[0])["values"][0])

    def _toggle_selected_branch_pause(self) -> None:
        code = self._selected_branch_code()
        if not code:
            return
        try:
            conn = connect_mariadb(self.settings, autocommit=True)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE adn_sucursales_sync SET PAUSADO_MANUAL = IF(PAUSADO_MANUAL=1,0,1) WHERE SUC_CODIGO=%s",
                    (code,),
                )
            conn.close()
            self._refresh_branches()
        except Exception as exc:
            messagebox.showerror("Sucursales", str(exc))

    def _toggle_selected_branch_active(self) -> None:
        code = self._selected_branch_code()
        if not code:
            return
        try:
            conn = connect_mariadb(self.settings, autocommit=True)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE adn_sucursales_sync SET ACTIVO = IF(ACTIVO=1,0,1) WHERE SUC_CODIGO=%s",
                    (code,),
                )
            conn.close()
            self._refresh_branches()
        except Exception as exc:
            messagebox.showerror("Sucursales", str(exc))

    def _refresh_queue(self) -> None:
        for tree in (self._outbox_tree, self._del_tree):
            for i in tree.get_children():
                tree.delete(i)
        try:
            conn = connect_mariadb(self.settings)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT EVENTO_ID, TABLA, OPERACION, ESTADO_GLOBAL, PK_JSON, CREATED_AT "
                    "FROM adn_sync_outbox ORDER BY EVENTO_ID DESC LIMIT 100"
                )
                for r in cur.fetchall():
                    self._outbox_tree.insert(
                        "", "end",
                        values=(r["EVENTO_ID"], r["TABLA"], r["OPERACION"], r["ESTADO_GLOBAL"], r["PK_JSON"], r["CREATED_AT"]),
                    )
                cur.execute(
                    "SELECT AUDIT_ID, TABLA, ESTADO_REVISION, PK_JSON, ORIGEN_USUARIO, CREATED_AT "
                    "FROM adn_sync_delete_audit ORDER BY AUDIT_ID DESC LIMIT 100"
                )
                for r in cur.fetchall():
                    self._del_tree.insert(
                        "", "end",
                        values=(r["AUDIT_ID"], r["TABLA"], r["ESTADO_REVISION"], r["PK_JSON"], r["ORIGEN_USUARIO"], r["CREATED_AT"]),
                    )
            conn.close()
        except Exception as exc:
            messagebox.showerror("Cola", str(exc))

    def _resolve_delete(self, new_state: str) -> None:
        sel = self._del_tree.selection()
        if not sel:
            return
        audit_id = self._del_tree.item(sel[0])["values"][0]
        try:
            conn = connect_mariadb(self.settings, autocommit=True)
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE adn_sync_delete_audit SET ESTADO_REVISION=%s, REVISADO_POR='GUI', REVISADO_AT=NOW() WHERE AUDIT_ID=%s",
                    (new_state, audit_id),
                )
            conn.close()
            self._refresh_queue()
        except Exception as exc:
            messagebox.showerror("Cuarentena", str(exc))

    def _run_reconcile_async(self, apply_fixes: bool) -> None:
        if self._task_running:
            messagebox.showwarning("Tarea en curso", "Ya hay una verificación o replicación en ejecución. Espera a que termine.")
            return

        branch = self._rec_branch.get().strip()
        codes = [branch] if branch else None

        self._task_running = True
        self._drift_btn_dry.configure(state="disabled")
        self._drift_btn_apply.configure(state="disabled")
        self._set_progress(0.0, "Preparando verificación de drift...", ACCENT)

        def _job() -> None:
            try:
                reps = run_drift_check(
                    self.settings,
                    branch_codes=codes,
                    apply_fixes=apply_fixes,
                    sync_fk_parents=bool(self._drift_fk_var.get()),
                    progress_callback=lambda pct, cur, tot, msg: self._set_progress(pct, msg, WARNING if apply_fixes else ACCENT),
                )
                def _done() -> None:
                    self._populate_drift(reps)
                    drifts = sum(1 for r in reps if r.has_drift)
                    fixed = sum(r.reconciliados for r in reps)
                    self._set_progress(
                        1.0,
                        f"Verificación completada: {len(reps)} evaluaciones | {drifts} con drift | {fixed} reconciliados",
                        SUCCESS,
                    )
                self.after(0, _done)
            except Exception as exc:
                self._set_progress(0.0, f"Error verificando drift: {exc}", DANGER)
                self.after(0, lambda: messagebox.showerror("Reconciliación", str(exc)))
            finally:
                def _unlock() -> None:
                    self._task_running = False
                    self._drift_btn_dry.configure(state="normal")
                    self._drift_btn_apply.configure(state="normal")
                self.after(0, _unlock)

        threading.Thread(target=_job, daemon=True).start()

    def _populate_drift(self, reps: List[Any]) -> None:
        for i in self._drift_tree.get_children():
            self._drift_tree.delete(i)
        for r in reps:
            self._drift_tree.insert(
                "", "end",
                values=(
                    r.suc_codigo, r.tabla, r.conteo_origen, r.conteo_destino,
                    r.faltantes_destino, r.extra_destino, r.diferencias_hash, r.reconciliados,
                ),
            )

    def _refresh_logs(self) -> None:
        src = self._log_source.get() if hasattr(self, "_log_source") else "Worker Local (memoria)"
        flt = self._log_filter.get() if hasattr(self, "_log_filter") else "Todos"
        show_sql = bool(self._log_show_sql.get()) if hasattr(self, "_log_show_sql") else True

        if "Servicio Windows" in src:
            raw_lines = read_service_log_tail(self.settings.log_dir, "adn_service.log", limit=350)
        else:
            raw_lines = get_recent_logs(350)

        lines: List[str] = []
        for entry in raw_lines:
            for sub in str(entry).splitlines():
                is_sql = "SQL>" in sub
                if not show_sql and is_sql:
                    continue
                if flt == "Solo SQL" and not is_sql:
                    continue
                if flt == "Errores / Warn" and ("[ERROR]" not in sub and "[WARNING]" not in sub and "[CRITICAL]" not in sub):
                    continue
                if is_sql:
                    # Insertar saltos legibles en cláusulas principales para evitar solapado/scroll horizontal
                    pretty = (
                        sub.replace(") VALUES (", ")\n             VALUES (")
                           .replace(" ON DUPLICATE KEY UPDATE ", "\n             ON DUPLICATE KEY UPDATE ")
                    )
                    lines.append(pretty)
                else:
                    lines.append(sub)

        text = "\n".join(lines)
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", tk.END)
        self._log_box.insert("1.0", text or "Sin eventos recientes para el filtro seleccionado.")
        self._log_box.see(tk.END)
        self._log_box.configure(state="disabled")

    def _schedule_refresh(self) -> None:
        self._refresh_dashboard()
        self._refresh_logs()
        self.after(5000, self._schedule_refresh)


def launch_gui() -> None:
    app = ADNReplicationApp()
    app.mainloop()
