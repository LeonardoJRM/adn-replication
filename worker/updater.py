"""
Control de versiones y verificación automática de actualizaciones contra
GitHub Releases (`LeonardoJRM/adn-replication`).

Usa únicamente la librería estándar de Python (urllib + json) para no
agregar dependencias ni peso extra al ejecutable.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from worker import __version__

GITHUB_REPO = "LeonardoJRM/adn-replication"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"

DownloadProgressCB = Callable[[float, str], None]


@dataclass(frozen=True)
class UpdateInfo:
    current_version: str
    latest_version: str
    has_update: bool
    release_url: str
    release_notes: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0


def parse_semver(version_str: str) -> Tuple[int, ...]:
    """Convierte 'v1.2.3' o '1.2.3-beta' en tupla comparable (1, 2, 3)."""
    cleaned = (version_str or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0, 0, 0)
    parts = [int(n) for n in nums[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(latest: str, current: str = __version__) -> bool:
    return parse_semver(latest) > parse_semver(current)


def _pick_exe_asset(assets: list[dict]) -> Tuple[str, str, int]:
    """Prefiere el instalador `ADNReplicationSetup-*.exe`; si no, usa cualquier `.exe`."""
    exes = [a for a in assets if str(a.get("name", "")).lower().endswith(".exe")]
    if not exes:
        return "", "", 0
    for a in exes:
        if "setup" in str(a.get("name", "")).lower():
            return str(a["name"]), str(a.get("browser_download_url") or ""), int(a.get("size") or 0)
    first = exes[0]
    return str(first["name"]), str(first.get("browser_download_url") or ""), int(first.get("size") or 0)


def check_for_updates(timeout: float = 6.0) -> Tuple[Optional[UpdateInfo], str]:
    """
    Consulta la última Release publicada en GitHub.
    Retorna `(UpdateInfo, '')` si tuvo éxito, o `(None, motivo_error)`.
    """
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"ADNReplication/{__version__}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return (
                UpdateInfo(
                    current_version=__version__,
                    latest_version=__version__,
                    has_update=False,
                    release_url=RELEASES_PAGE_URL,
                ),
                "",
            )
        return None, f"GitHub respondió HTTP {exc.code}"
    except Exception as exc:
        return None, f"No se pudo consultar actualizaciones: {exc}"

    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("vV") or __version__
    html_url = str(data.get("html_url") or RELEASES_PAGE_URL)
    notes = str(data.get("body") or "").strip()
    asset_name, asset_url, asset_size = _pick_exe_asset(list(data.get("assets") or []))

    return (
        UpdateInfo(
            current_version=__version__,
            latest_version=latest,
            has_update=is_newer_version(latest, __version__),
            release_url=html_url,
            release_notes=notes,
            asset_name=asset_name,
            asset_url=asset_url,
            asset_size=asset_size,
        ),
        "",
    )


def download_update_asset(
    info: UpdateInfo,
    progress_cb: Optional[DownloadProgressCB] = None,
) -> Path:
    """Descarga el `.exe` de la nueva versión en `%TEMP%\\ADNReplicationUpdate`."""
    if not info.asset_url:
        raise ValueError("La nueva versión no incluye un archivo .exe descargable en GitHub Releases.")

    dest_dir = Path(tempfile.gettempdir()) / "ADNReplicationUpdate"
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = info.asset_name or f"ADNReplicationSetup-{info.latest_version}.exe"
    target = dest_dir / filename

    req = urllib.request.Request(
        info.asset_url,
        headers={"User-Agent": f"ADNReplication/{__version__}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or info.asset_size or 0)
        downloaded = 0
        chunk_size = 64 * 1024
        with open(target, "wb") as fh:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                fh.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total > 0:
                    pct = min(1.0, downloaded / total)
                    mb_done = downloaded / (1024 * 1024)
                    mb_tot = total / (1024 * 1024)
                    progress_cb(pct, f"Descargando {filename}: {mb_done:.1f} / {mb_tot:.1f} MB...")

    if progress_cb:
        progress_cb(1.0, f"Descarga completa: {filename}")
    return target


def launch_downloaded_installer(installer_path: Path) -> None:
    """Ejecuta el instalador o ejecutable descargado."""
    if os.name == "nt":
        os.startfile(str(installer_path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen([str(installer_path)])
