#!/usr/bin/env python3
"""
Genera el icono oficial de ADNReplication (`assets/adn_sync.png` y `assets/adn_sync.ico`)
con supersampling 4x para bordes ultra suaves.
"""
from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"


def _draw_arrow_arc(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    start_deg: float,
    end_deg: float,
    width: int,
    color: tuple[int, int, int, int],
) -> None:
    bbox = [cx - r, cy - r, cx + r, cy + r]
    draw.arc(bbox, start=start_deg, end=end_deg, fill=color, width=width)

    # Punta de flecha tangente exacta al extremo `end_deg` (sentido horario en PIL)
    rad = math.radians(end_deg)
    # En coords de pantalla (y hacia abajo), el ángulo crece en sentido horario:
    # tangente = (-sin(rad), cos(rad)), normal radial = (cos(rad), sin(rad))
    tip_r = r - width / 2.0
    ex = cx + tip_r * math.cos(rad)
    ey = cy + tip_r * math.sin(rad)

    tx, ty = -math.sin(rad), math.cos(rad)
    nx, ny = math.cos(rad), math.sin(rad)

    head_len = width * 2.05
    head_half = width * 1.18

    p_tip = (ex + tx * head_len, ey + ty * head_len)
    p_left = (ex + nx * head_half, ey + ny * head_half)
    p_right = (ex - nx * head_half, ey - ny * head_half)
    draw.polygon([p_tip, p_left, p_right], fill=color)


def build_icon() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    # Supersampling 2x (1024 -> 512) para antialiasing nítido
    s = 1024
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 48
    draw.rounded_rectangle(
        [pad, pad, s - pad, s - pad],
        radius=210,
        fill=(11, 17, 32, 255),
        outline=(6, 182, 212, 235),
        width=24,
    )
    draw.rounded_rectangle(
        [pad + 44, pad + 44, s - pad - 44, s - pad - 44],
        radius=170,
        outline=(30, 41, 59, 255),
        width=10,
    )

    cx, cy = s / 2, s / 2
    r = 286
    arc_w = 58

    cyan = (6, 182, 212, 255)
    emerald = (16, 185, 129, 255)
    light = (241, 245, 249, 255)
    sky = (56, 189, 248, 255)

    # Dos arcos simétricos con puntas tangentes perfectas
    _draw_arrow_arc(draw, cx, cy, r, start_deg=202, end_deg=332, width=arc_w, color=cyan)
    _draw_arrow_arc(draw, cx, cy, r, start_deg=22, end_deg=152, width=arc_w, color=emerald)

    # Nodos centrales simbolizando Sitio A <-> Sitio B (ADN)
    dx, dy = 105, 68
    draw.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=light, width=22)
    draw.line([(cx - dx, cy + dy), (cx + dx, cy - dy)], fill=sky, width=16)

    nr = 46
    draw.ellipse([cx - dx - nr, cy - dy - nr, cx - dx + nr, cy - dy + nr], fill=cyan)
    draw.ellipse([cx + dx - nr, cy + dy - nr, cx + dx + nr, cy + dy + nr], fill=emerald)

    # Puntos secundarios pequeños
    sr = 22
    draw.ellipse([cx + dx - sr, cy - dy - sr, cx + dx + sr, cy - dy + sr], fill=sky)
    draw.ellipse([cx - dx - sr, cy + dy - sr, cx - dx + sr, cy + dy + sr], fill=sky)

    # Centro luminoso
    cr = 28
    draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=light)

    final_img = img.resize((512, 512), Image.Resampling.LANCZOS)
    png_path = ASSETS_DIR / "adn_sync.png"
    ico_path = ASSETS_DIR / "adn_sync.ico"

    final_img.save(png_path, format="PNG")
    final_img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"[OK] Iconos generados (antialias): {png_path} | {ico_path}")


if __name__ == "__main__":
    build_icon()
