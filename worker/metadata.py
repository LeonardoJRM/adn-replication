"""
Metadatos canónicos de las 12 tablas maestras de ADN (MariaDB 10.3.23).

El orden topológico fue corregido con base en las Foreign Keys reales:
  - adn_undagru referencia a adn_productos (UGR_PDT_CODIGO -> PDT_CODIGO),
    por lo que debe aplicarse DESPUÉS de adn_productos.
  - adn_undmulti y adn_barras referencian a adn_undagru.
  - adn_undprod y adn_ubicaprod referencian a adn_productos.
  - adn_productos referencia a adn_marcas, adn_departamentos, adn_categorias,
    adn_grupos y adn_proveedores.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class TableSpec:
    name: str
    order: int
    pk_columns: List[str]
    auto_increment_columns: List[str] = field(default_factory=list)
    notes: str = ""
    has_natural_key: bool = True
    tier: str = "critical"  # "critical" (3-5s) | "catalog" (30s)
    default_interval_sec: int = 5


# Orden topológico real (1 -> 12)
MASTER_TABLES: List[TableSpec] = [
    TableSpec(
        name="adn_marcas",
        order=10,
        pk_columns=["MAR_CODIGO"],
        notes="Catálogo base de marcas",
        tier="catalog",
        default_interval_sec=30,
    ),
    TableSpec(
        name="adn_departamentos",
        order=20,
        pk_columns=["DEP_CODIGO"],
        notes="Catálogo base de departamentos",
        tier="catalog",
        default_interval_sec=30,
    ),
    TableSpec(
        name="adn_categorias",
        order=30,
        pk_columns=["CAT_CODIGO"],
        notes="Catálogo base de categorías",
        tier="catalog",
        default_interval_sec=30,
    ),
    TableSpec(
        name="adn_grupos",
        order=40,
        pk_columns=["GPO_CODIGO"],
        notes="Catálogo de grupos (FKs externas a adn_cuentas)",
        tier="catalog",
        default_interval_sec=30,
    ),
    TableSpec(
        name="adn_clientes",
        order=50,
        pk_columns=["CLT_CODIGO"],
        notes="Entidad clientes (FKs externas a tablas auxiliares de cliente/geo)",
        tier="critical",
        default_interval_sec=5,
    ),
    TableSpec(
        name="adn_proveedores",
        order=60,
        pk_columns=["PVD_CODIGO"],
        notes="Entidad proveedores (FKs externas a adn_cuentas/contribuyente)",
        tier="critical",
        default_interval_sec=10,
    ),
    TableSpec(
        name="adn_productos",
        order=70,
        pk_columns=["PDT_CODIGO"],
        auto_increment_columns=["PDT_ID"],
        notes="PDT_ID es AUTO_INCREMENT UNIQUE: se excluye en destino para evitar colisiones",
        tier="critical",
        default_interval_sec=5,
    ),
    TableSpec(
        name="adn_undagru",
        order=80,
        pk_columns=["UGR_PDT_CODIGO", "UGR_UND_ID"],
        notes="Movido después de adn_productos por FK real UGR_PDT_CODIGO -> PDT_CODIGO",
        tier="critical",
        default_interval_sec=5,
    ),
    TableSpec(
        name="adn_undprod",
        order=90,
        pk_columns=["UPP_PDT_CODIGO"],
        notes="Extensión de unidad principal por producto",
        tier="critical",
        default_interval_sec=5,
    ),
    TableSpec(
        name="adn_undmulti",
        order=100,
        pk_columns=["mul_ugr_pdt_codigo", "mul_ugr_und_id", "mul_multiplo"],
        notes="Respeta mayúsculas/minúsculas reales de columnas mul_*",
        tier="critical",
        default_interval_sec=5,
    ),
    TableSpec(
        name="adn_barras",
        order=110,
        pk_columns=["BAR_BARRA"],
        notes="Clave única real BAR_BARRA (no tiene PRIMARY KEY declarada)",
        tier="critical",
        default_interval_sec=5,
    ),
    TableSpec(
        name="adn_ubicaprod",
        order=120,
        pk_columns=["UBI_ID"],
        auto_increment_columns=["UBI_ID"],
        has_natural_key=False,
        notes=(
            "ADVERTENCIA: la única PK actual es UBI_ID (AUTO_INCREMENT). "
            "Mientras no se defina clave natural compuesta (ej. UBI_PDT_CODIGO + ubicación), "
            "el worker advierte y requiere confirmación o mapeo explícito."
        ),
        tier="critical",
        default_interval_sec=10,
    ),
]

TABLE_SPECS_BY_NAME: Dict[str, TableSpec] = {t.name.lower(): t for t in MASTER_TABLES}

# PK_MAP configurable/exportable para generadores y worker
PK_MAP: Dict[str, List[str]] = {t.name: list(t.pk_columns) for t in MASTER_TABLES}

ORDER_MAP: Dict[str, int] = {t.name: t.order for t in MASTER_TABLES}

AUTO_INC_EXCLUDE_MAP: Dict[str, List[str]] = {
    t.name: list(t.auto_increment_columns)
    for t in MASTER_TABLES
    if t.auto_increment_columns
}


def get_table_spec(table_name: str) -> TableSpec:
    spec = TABLE_SPECS_BY_NAME.get(table_name.lower())
    if spec is None:
        raise KeyError(f"Tabla no registrada en MASTER_TABLES: {table_name}")
    return spec
