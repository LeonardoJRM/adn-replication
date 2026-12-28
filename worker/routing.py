"""
Enrutamiento selectivo de `adn_clientes` según:
  - `adn_sincro_external` (`ID -> SE_DB`)
  - `adn_clientes.CLT_EMP_ASOCIADAS`
  - (Opcional, con switch `SINCRO_EXTERNAL_ENABLED`):
      * `adn_clientes.CLT_VEN_CODIGO`
      * `adn_vendedores.VEN_ID_ENTERPRISE_EXTERNAL`
      * `adn_clirutas.CRT_VEN_CODIGO`

Regla cuando `SINCRO_EXTERNAL_ENABLED = True`:
  1. Se obtiene `VEN_ID_ENTERPRISE_EXTERNAL` desde `adn_vendedores` para `CLT_VEN_CODIGO`.
  2. Se verifica si `CLT_VEN_CODIGO` existe en `adn_clirutas` mediante `CRT_VEN_CODIGO`.
  3. En ambos casos (exista o no en `adn_clirutas`), debe existir correlación entre
     `VEN_ID_ENTERPRISE_EXTERNAL` y `CLT_EMP_ASOCIADAS`:
       - Si existe en `adn_clirutas` y `VEN_ID_ENTERPRISE_EXTERNAL` está en `CLT_EMP_ASOCIADAS`:
         replica en las empresas asignadas mediante `adn_sincro_external`.
       - Si NO existe en `adn_clirutas`, valida directamente `VEN_ID_ENTERPRISE_EXTERNAL`
         contra `CLT_EMP_ASOCIADAS` y replica únicamente en la empresa correlacionada.
       - Si no existe correlación entre los campos de empresa -> NO sincronizar.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Set, Tuple

import pymysql

from worker.db import quote_ident


def parse_associated_ids(raw_value: Any) -> Set[str]:
    """Convierte '2, 1' -> {'2', '1'}. Ignora vacíos."""
    if raw_value is None:
        return set()
    text = str(raw_value).strip()
    if not text:
        return set()
    return {tok.strip() for tok in text.split(",") if tok.strip()}


def parse_duration_seconds(raw: str, default: int = 60) -> int:
    """
    Acepta segundos ('60', '30s') o minutos ('1m', '5m') o horas ('1h').
    Retorna entero en segundos (>= 1).
    """
    text = (raw or "").strip().lower()
    if not text:
        return default
    try:
        if text.endswith("s"):
            return max(1, int(float(text[:-1].strip())))
        if text.endswith("m"):
            return max(1, int(float(text[:-1].strip()) * 60))
        if text.endswith("h"):
            return max(1, int(float(text[:-1].strip()) * 3600))
        return max(1, int(float(text)))
    except ValueError:
        raise ValueError(f"Tiempo inválido: '{raw}'. Use por ejemplo: 5s, 30s, 1m, 5m o 60.")


def format_duration_short(seconds: int | float) -> str:
    sec = int(round(float(seconds)))
    if sec >= 3600 and sec % 3600 == 0:
        return f"{sec // 3600}h ({sec}s)"
    if sec >= 60 and sec % 60 == 0:
        return f"{sec // 60}m ({sec}s)"
    return f"{sec}s"


def load_external_branch_map(
    conn: pymysql.Connection, source_schema: str
) -> Dict[str, str]:
    """
    Lee `source_schema.adn_sincro_external` y retorna `{str(ID): SE_DB.lower()}`.
    Si la tabla no existe, retorna `{}` sin lanzar error.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT `ID`, `SE_DB` FROM {quote_ident(source_schema)}.`adn_sincro_external`"
            )
            rows = cur.fetchall()
    except pymysql.MySQLError:
        return {}

    mapping: Dict[str, str] = {}
    for r in rows:
        row_ci = {k.lower(): v for k, v in r.items()}
        ext_id = row_ci.get("id")
        se_db = row_ci.get("se_db")
        if ext_id is None or not se_db:
            continue
        db_name = str(se_db).strip().lower()
        if db_name:
            mapping[str(ext_id).strip()] = db_name
    return mapping


def load_vendor_external_map(
    conn: pymysql.Connection, source_schema: str
) -> Dict[str, str]:
    """
    Lee `adn_vendedores` y retorna `{VEN_CODIGO: str(VEN_ID_ENTERPRISE_EXTERNAL)}`.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT `VEN_CODIGO`, `VEN_ID_ENTERPRISE_EXTERNAL` "
                f"FROM {quote_ident(source_schema)}.`adn_vendedores`"
            )
            rows = cur.fetchall()
    except pymysql.MySQLError:
        return {}

    out: Dict[str, str] = {}
    for r in rows:
        row_ci = {k.lower(): v for k, v in r.items()}
        v_code = row_ci.get("ven_codigo")
        v_ext = row_ci.get("ven_id_enterprise_external")
        if v_code is None:
            continue
        v_ext_str = "" if v_ext is None else str(v_ext).strip()
        out[str(v_code).strip()] = v_ext_str
    return out


def load_clirutas_vendors(
    conn: pymysql.Connection, source_schema: str
) -> Set[str]:
    """Retorna el conjunto de `CRT_VEN_CODIGO` existentes en `adn_clirutas`."""
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT DISTINCT `CRT_VEN_CODIGO` "
                f"FROM {quote_ident(source_schema)}.`adn_clirutas`"
            )
            rows = cur.fetchall()
    except pymysql.MySQLError:
        return set()

    out: Set[str] = set()
    for r in rows:
        row_ci = {k.lower(): v for k, v in r.items()}
        code = row_ci.get("crt_ven_codigo")
        if code is not None and str(code).strip():
            out.add(str(code).strip())
    return out


def evaluate_client_external_correlation(
    row: Dict[str, Any],
    dest_schema: str,
    ext_map: Dict[str, str],
    vendor_ext_map: Dict[str, str],
    clirutas_vendors: Set[str],
) -> Tuple[bool, str]:
    """
    Evalúa la correlación estricta para `Sincronización Sucursales External`:
      - `CLT_VEN_CODIGO` -> `adn_vendedores.VEN_ID_ENTERPRISE_EXTERNAL`
      - Verifica existencia en `adn_clirutas` (`CRT_VEN_CODIGO`)
      - Correlaciona `VEN_ID_ENTERPRISE_EXTERNAL` con `CLT_EMP_ASOCIADAS`
    """
    row_ci = {k.lower(): v for k, v in row.items()}
    dest_low = dest_schema.strip().lower()

    emp_raw = row_ci.get("clt_emp_asociadas")
    emp_ids = parse_associated_ids(emp_raw)
    ven_code_raw = row_ci.get("clt_ven_codigo")
    ven_code = "" if ven_code_raw is None else str(ven_code_raw).strip()

    if not ven_code:
        return False, "Sucursales External: cliente sin CLT_VEN_CODIGO asignado"

    ven_ext_id = vendor_ext_map.get(ven_code, "").strip()
    if not ven_ext_id:
        return (
            False,
            f"Sucursales External: vendedor '{ven_code}' sin VEN_ID_ENTERPRISE_EXTERNAL",
        )

    if not emp_ids:
        return (
            False,
            f"Sucursales External: cliente sin CLT_EMP_ASOCIADAS (vendedor='{ven_code}', emp_ext='{ven_ext_id}')",
        )

    has_cliruta = ven_code in clirutas_vendors
    correlates = (ven_ext_id in emp_ids) or ("0" in emp_ids and ven_ext_id in ext_map)

    if not correlates:
        return (
            False,
            f"Sucursales External: sin correlación (VEN_ID_ENTERPRISE_EXTERNAL='{ven_ext_id}' "
            f"no existe en CLT_EMP_ASOCIADAS='{emp_raw}', clirutas={'SI' if has_cliruta else 'NO'})",
        )

    if has_cliruta:
        # Existe en adn_clirutas -> replica en las empresas asignadas mediante adn_sincro_external
        if "0" in emp_ids:
            allowed_dbs = set(ext_map.values())
        else:
            allowed_dbs = {ext_map[i] for i in emp_ids if i in ext_map}
        if dest_low in allowed_dbs:
            return True, ""
        return (
            False,
            f"Sucursales External (en adn_clirutas): destino '{dest_schema}' fuera de [{','.join(sorted(allowed_dbs))}]",
        )

    # No existe en adn_clirutas -> usa la correlación directa de adn_vendedores contra adn_clientes
    mapped_db = ext_map.get(ven_ext_id, "").lower()
    if mapped_db and dest_low == mapped_db:
        return True, ""
    return (
        False,
        f"Sucursales External (sin adn_clirutas): vendedor '{ven_code}' -> ID='{ven_ext_id}' "
        f"({mapped_db or 'sin BD'}), no '{dest_schema}'",
    )


def is_client_allowed_for_branch(
    row: Dict[str, Any],
    dest_schema: str,
    ext_map: Optional[Dict[str, str]],
    *,
    external_strict: bool = False,
    vendor_ext_map: Optional[Dict[str, str]] = None,
    clirutas_vendors: Optional[Set[str]] = None,
) -> Tuple[bool, str]:
    """
    Evalúa si un registro de `adn_clientes` debe replicarse a `dest_schema`.
    Retorna `(permitido, motivo)`.
    """
    if not ext_map:
        return True, ""

    row_ci = {k.lower(): v for k, v in row.items()}
    if "clt_emp_asociadas" not in row_ci:
        return True, ""

    if external_strict:
        return evaluate_client_external_correlation(
            row=row,
            dest_schema=dest_schema,
            ext_map=ext_map,
            vendor_ext_map=vendor_ext_map or {},
            clirutas_vendors=clirutas_vendors or set(),
        )

    raw = row_ci.get("clt_emp_asociadas")
    ids = parse_associated_ids(raw)

    # Vacío, NULL o contiene '0' -> cliente global (todas las sucursales)
    if not ids or "0" in ids:
        return True, ""

    allowed_dbs = {ext_map[i] for i in ids if i in ext_map}
    dest_low = dest_schema.strip().lower()
    if dest_low in allowed_dbs:
        return True, ""

    allowed_label = ",".join(sorted(allowed_dbs)) if allowed_dbs else "ninguna BD válida"
    return (
        False,
        f"Cliente omitido: CLT_EMP_ASOCIADAS='{raw}' -> solo [{allowed_label}], no '{dest_schema}'",
    )


def is_vendor_allowed_for_branch(
    row: Dict[str, Any],
    dest_schema: str,
    ext_map: Optional[Dict[str, str]],
) -> Tuple[bool, str]:
    """
    Evalúa si un registro de `adn_vendedores` debe replicarse a `dest_schema`
    según `VEN_ID_ENTERPRISE_EXTERNAL` y `adn_sincro_external` (`ID -> SE_DB`).

    - Vacío, NULL o `'0'` -> vendedor global (aplica a todas las sucursales).
    - Valor numérico (ej. `'2'` o `'2,1'`) -> replica solo en la(s) BD(s) correspondiente(s).
    """
    if not ext_map:
        return True, ""

    row_ci = {k.lower(): v for k, v in row.items()}
    if "ven_id_enterprise_external" not in row_ci:
        return True, ""

    raw = row_ci.get("ven_id_enterprise_external")
    ids = parse_associated_ids(raw)
    if not ids or "0" in ids:
        return True, ""

    allowed_dbs = {ext_map[i] for i in ids if i in ext_map}
    dest_low = dest_schema.strip().lower()
    if dest_low in allowed_dbs:
        return True, ""

    allowed_label = ",".join(sorted(allowed_dbs)) if allowed_dbs else "ninguna BD válida"
    return (
        False,
        f"Vendedor omitido: VEN_ID_ENTERPRISE_EXTERNAL='{raw}' -> solo [{allowed_label}], no '{dest_schema}'",
    )
