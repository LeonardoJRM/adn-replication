"""
Motor de sincronización de documentos / CXC (`adn_doccli`) desde sucursales
(`ADNxxx`) hacia el maestro (`ADN`).

Soporta por cada regla:
  1. Múltiples tipos de documento por sucursal.
  2. Mapeo `TIPODOC_ORIGEN -> TIPODOC_DESTINO` (ej. `ADN001: NEN -> ADN: NEND`).
  3. Modo de numeración `DCL_NUMERO`:
       - `COPIA_ORIGEN`: conserva el mismo número de origen.
       - `CORRELATIVO_MASTER`: calcula el siguiente correlativo en el maestro,
         preservando prefijo/relleno con ceros, y guarda la equivalencia en
         `adn_sync_doccli_map` para evitar duplicados en re-ejecuciones.
  4. Fórmula SQL dinámica para `CAMPO_COMENTARIO` (ej. `DCL_DESCRIDOWN`) con
     soporte de `@Sucursal`, columnas `DCL_*`, `VEN_NOMBRE` y `CLT_NOMBRE`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import pymysql

from worker.config import Settings
from worker.db import connect_mariadb, quote_ident
from worker.schema_inspector import SchemaInspector

DocProgressCallback = Callable[[float, str], None]

DEFAULT_COMMENT_FORMULA = (
    "CONCAT(@Sucursal, ' ', DCL_TDT_CODIGO, ':', DCL_NUMERO, ' ', "
    "DCL_VEN_CODIGO, '-', COALESCE(VEN_NOMBRE, ''), ' ', "
    "DCL_CLT_CODIGO, '-', COALESCE(CLT_NOMBRE, ''))"
)


@dataclass
class DocCliRule:
    regla_id: int
    suc_codigo: str
    schema_origen: str
    tipodoc_origen: str
    tipodoc_destino: str
    modo_numero: str  # 'COPIA_ORIGEN' | 'CORRELATIVO_MASTER'
    campo_comentario: str
    formula_comentario: str
    activa: bool
    ultimo_sync_at: str = ""
    tipodoc_devolucion_permitidos: str = ""


def increment_correlativo(last_numero: Optional[str]) -> str:
    """
    Calcula el siguiente correlativo preservando prefijo y relleno de ceros:
      - None / ''       -> '0000000001'
      - '0000000123'    -> '0000000124'
      - 'NEND-0042'     -> 'NEND-0043'
      - '99'            -> '100'
    """
    if not last_numero or not str(last_numero).strip():
        return "0000000001"
    text = str(last_numero).strip()
    m = re.match(r"^(.*?)(\d+)$", text)
    if not m:
        return f"{text}1"
    prefix, digits = m.group(1), m.group(2)
    next_val = int(digits) + 1
    return f"{prefix}{str(next_val).zfill(len(digits))}"


def ensure_doccli_columns(conn: pymysql.Connection) -> None:
    """Migración segura: agrega TIPODOC_DEVOLUCION_PERMITIDOS si falta en BD existente."""
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) AS c
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'adn_sync_doccli_reglas'
                  AND COLUMN_NAME = 'TIPODOC_DEVOLUCION_PERMITIDOS'
                """
            )
            if int(cur.fetchone()["c"]) == 0:
                cur.execute(
                    "ALTER TABLE `adn_sync_doccli_reglas` "
                    "ADD COLUMN `TIPODOC_DEVOLUCION_PERMITIDOS` VARCHAR(120) NULL DEFAULT NULL "
                    "AFTER `TIPODOC_DESTINO`"
                )
                conn.commit()
    except pymysql.MySQLError:
        conn.rollback()


def list_doccli_rules(conn: pymysql.Connection, only_active: bool = False) -> List[DocCliRule]:
    ensure_doccli_columns(conn)
    sql = """
        SELECT
          r.REGLA_ID, r.SUC_CODIGO, s.SCHEMA_DESTINO AS SCHEMA_ORIGEN,
          r.TIPODOC_ORIGEN, r.TIPODOC_DESTINO, r.TIPODOC_DEVOLUCION_PERMITIDOS,
          r.MODO_NUMERO, r.CAMPO_COMENTARIO, r.FORMULA_COMENTARIO, r.ACTIVA, r.ULTIMO_SYNC_AT
        FROM adn_sync_doccli_reglas r
        INNER JOIN adn_sucursales_sync s ON s.SUC_CODIGO = r.SUC_CODIGO
    """
    if only_active:
        sql += " WHERE r.ACTIVA = 1"
    sql += " ORDER BY r.SUC_CODIGO ASC, r.TIPODOC_ORIGEN ASC, r.TIPODOC_DESTINO ASC"

    with conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()

    return [
        DocCliRule(
            regla_id=int(r["REGLA_ID"]),
            suc_codigo=str(r["SUC_CODIGO"]),
            schema_origen=str(r["SCHEMA_ORIGEN"]),
            tipodoc_origen=str(r["TIPODOC_ORIGEN"]),
            tipodoc_destino=str(r["TIPODOC_DESTINO"]),
            modo_numero=str(r["MODO_NUMERO"]),
            campo_comentario=str(r.get("CAMPO_COMENTARIO") or ""),
            formula_comentario=str(r.get("FORMULA_COMENTARIO") or ""),
            activa=bool(r["ACTIVA"]),
            ultimo_sync_at=str(r.get("ULTIMO_SYNC_AT") or "-"),
            tipodoc_devolucion_permitidos=str(r.get("TIPODOC_DEVOLUCION_PERMITIDOS") or ""),
        )
        for r in rows
    ]


def parse_dev_transform_map(raw_value: Optional[str]) -> Dict[str, str]:
    """
    Parsea reglas de transformación de devoluciones:
      - 'DEVN:DEVND, DEV:DEVD' -> {'DEVN': 'DEVND', 'DEV': 'DEVD'}
      - 'DEVN->DEVND'          -> {'DEVN': 'DEVND'}
      - 'DEVN'                 -> {'DEVN': ''}  (permitida, sin destino forzado aquí)
    """
    out: Dict[str, str] = {}
    if not raw_value:
        return out
    for token in str(raw_value).split(","):
        item = token.strip().upper()
        if not item:
            continue
        if "->" in item:
            src, dst = item.split("->", 1)
            src, dst = src.strip(), dst.strip()
            if src:
                out[src] = dst
        elif ":" in item:
            src, dst = item.split(":", 1)
            src, dst = src.strip(), dst.strip()
            if src:
                out[src] = dst
        else:
            out[item] = ""
    return out


def normalize_dev_transform_str(raw_value: Optional[str]) -> str:
    m = parse_dev_transform_map(raw_value)
    parts: List[str] = []
    for src, dst in m.items():
        parts.append(f"{src}:{dst}" if dst else src)
    return ",".join(parts)


def combine_dev_orig_dest(dev_orig_raw: Optional[str], dev_dest_raw: Optional[str]) -> str:
    """
    Combina los campos separados DEV Origen y DEV Destino al formato interno
    almacenado en `TIPODOC_DEVOLUCION_PERMITIDOS`:
      - orig='DEVN', dest='DEVND'                -> 'DEVN:DEVND'
      - orig='DEVN,DEV', dest='DEVND,DEVD'       -> 'DEVN:DEVND,DEV:DEVD'
      - orig='DEVN,DEV', dest='DEVND'            -> 'DEVN:DEVND,DEV:DEVND'
      - orig='DEVN', dest=''                     -> 'DEVN'
      - orig='', dest=''                         -> ''
    """
    orig_list = [t.strip().upper() for t in (dev_orig_raw or "").split(",") if t.strip()]
    dest_list = [t.strip().upper() for t in (dev_dest_raw or "").split(",") if t.strip()]
    if not orig_list:
        if dest_list:
            raise ValueError("Debes indicar al menos un DEV Origen si defines DEV Destino.")
        return ""
    if not dest_list:
        return ",".join(orig_list)
    if len(dest_list) == 1:
        return ",".join(f"{o}:{dest_list[0]}" for o in orig_list)
    if len(dest_list) == len(orig_list):
        return ",".join(f"{o}:{d}" for o, d in zip(orig_list, dest_list))
    raise ValueError(
        f"Cantidad incompatible en devoluciones: {len(orig_list)} DEV origen vs {len(dest_list)} DEV destino. "
        "Usa 1 destino para todos, déjalo vacío, o indica la misma cantidad separados por coma."
    )


def split_dev_orig_dest(raw_value: Optional[str]) -> Tuple[str, str]:
    """Separa `TIPODOC_DEVOLUCION_PERMITIDOS` en `(dev_origen, dev_destino)`."""
    dm = parse_dev_transform_map(raw_value)
    if not dm:
        return "", ""
    orig = ",".join(dm.keys())
    dests = [v for v in dm.values() if v]
    if not dests:
        return orig, ""
    return orig, ",".join(v for v in dm.values())


def save_doccli_rule(
    conn: pymysql.Connection,
    suc_codigo: str,
    tipodoc_origen: str,
    tipodoc_destino: str,
    modo_numero: str,
    campo_comentario: str,
    formula_comentario: str,
    activa: bool = True,
    tipodoc_devolucion_permitidos: str = "",
) -> None:
    if modo_numero not in ("COPIA_ORIGEN", "CORRELATIVO_MASTER"):
        raise ValueError("modo_numero debe ser COPIA_ORIGEN o CORRELATIVO_MASTER.")
    ensure_doccli_columns(conn)
    dev_norm = normalize_dev_transform_str(tipodoc_devolucion_permitidos)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO adn_sync_doccli_reglas
              (SUC_CODIGO, TIPODOC_ORIGEN, TIPODOC_DESTINO, TIPODOC_DEVOLUCION_PERMITIDOS,
               MODO_NUMERO, CAMPO_COMENTARIO, FORMULA_COMENTARIO, ACTIVA)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              TIPODOC_DEVOLUCION_PERMITIDOS = VALUES(TIPODOC_DEVOLUCION_PERMITIDOS),
              MODO_NUMERO = VALUES(MODO_NUMERO),
              CAMPO_COMENTARIO = VALUES(CAMPO_COMENTARIO),
              FORMULA_COMENTARIO = VALUES(FORMULA_COMENTARIO),
              ACTIVA = VALUES(ACTIVA)
            """,
            (
                suc_codigo.strip().upper(),
                tipodoc_origen.strip().upper(),
                tipodoc_destino.strip().upper(),
                dev_norm or None,
                modo_numero,
                campo_comentario.strip() or None,
                formula_comentario.strip() or None,
                1 if activa else 0,
            ),
        )
    conn.commit()


def save_doccli_rules_batch(
    conn: pymysql.Connection,
    suc_codigo: str,
    tipodoc_origen_raw: str,
    tipodoc_destino_raw: str,
    modo_numero: str,
    campo_comentario: str,
    formula_comentario: str,
    activa: bool = True,
    tipodoc_devolucion_permitidos: str = "",
) -> List[Tuple[str, str]]:
    """
    Permite guardar una o varias reglas separadas por coma:
      - origen='NEN', destino='NEND'                  -> [('NEN', 'NEND')]
      - origen='NEN, FAV', destino='NEND, FAVD'       -> [('NEN', 'NEND'), ('FAV', 'FAVD')]
      - origen='NEN, FAV', destino='NEND'             -> [('NEN', 'NEND'), ('FAV', 'NEND')]
      - origen='NEN, FAV', destino=''                 -> [('NEN', 'NEN'), ('FAV', 'FAV')]
    """
    orig_list = [t.strip().upper() for t in (tipodoc_origen_raw or "").split(",") if t.strip()]
    dest_list = [t.strip().upper() for t in (tipodoc_destino_raw or "").split(",") if t.strip()]
    if not orig_list:
        raise ValueError("Debes indicar al menos un Tipo doc. origen.")

    pairs: List[Tuple[str, str]] = []
    if not dest_list:
        pairs = [(o, o) for o in orig_list]
    elif len(dest_list) == 1:
        pairs = [(o, dest_list[0]) for o in orig_list]
    elif len(dest_list) == len(orig_list):
        pairs = list(zip(orig_list, dest_list))
    else:
        raise ValueError(
            f"Cantidad incompatible: {len(orig_list)} tipos de origen vs {len(dest_list)} de destino. "
            "Usa 1 destino para todos, déjalo vacío, o indica la misma cantidad separados por coma."
        )

    for orig, dest in pairs:
        save_doccli_rule(
            conn,
            suc_codigo=suc_codigo,
            tipodoc_origen=orig,
            tipodoc_destino=dest,
            modo_numero=modo_numero,
            campo_comentario=campo_comentario,
            formula_comentario=formula_comentario,
            activa=activa,
            tipodoc_devolucion_permitidos=tipodoc_devolucion_permitidos,
        )

    # Si se especificó transformación explícita de devolución (ej. DEVN:DEVND),
    # crear/actualizar automáticamente la regla compañera para que sea visible y ejecutable.
    dev_map = parse_dev_transform_map(tipodoc_devolucion_permitidos)
    existing_pairs = set(pairs)
    for dev_orig, dev_dest in dev_map.items():
        if dev_orig and dev_dest and (dev_orig, dev_dest) not in existing_pairs:
            save_doccli_rule(
                conn,
                suc_codigo=suc_codigo,
                tipodoc_origen=dev_orig,
                tipodoc_destino=dev_dest,
                modo_numero=modo_numero,
                campo_comentario=campo_comentario,
                formula_comentario=formula_comentario,
                activa=activa,
                tipodoc_devolucion_permitidos="",
            )
            pairs.append((dev_orig, dev_dest))
            existing_pairs.add((dev_orig, dev_dest))
    return pairs


def toggle_doccli_rule(conn: pymysql.Connection, regla_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE adn_sync_doccli_reglas SET ACTIVA = IF(ACTIVA = 1, 0, 1) WHERE REGLA_ID = %s",
            (int(regla_id),),
        )
    conn.commit()


def delete_doccli_rule(conn: pymysql.Connection, regla_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM adn_sync_doccli_reglas WHERE REGLA_ID = %s", (int(regla_id),))
    conn.commit()


def list_tipodoc_entries(conn: pymysql.Connection, schema: str) -> List[Tuple[str, str]]:
    """
    Obtiene `(codigo, descripcion)` desde `adn_tipodoc` (o solo código desde `adn_doccli`).
    """
    fq_td = f"{quote_ident(schema)}.`adn_tipodoc`"
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT `TDT_CODIGO`, `TDT_DESCRIPCION` FROM {fq_td} ORDER BY `TDT_CODIGO` ASC"
            )
            rows = cur.fetchall()
            out = [
                (str(r["TDT_CODIGO"]).strip(), str(r.get("TDT_DESCRIPCION") or "").strip())
                for r in rows
                if r.get("TDT_CODIGO")
            ]
            if out:
                return out
    except pymysql.MySQLError:
        pass

    return [(code, "") for code in list_tipodoc_codes(conn, schema)]


def list_tipodoc_codes(conn: pymysql.Connection, schema: str) -> List[str]:
    """Obtiene los códigos de tipo de documento desde `adn_tipodoc` (o fallback desde `adn_doccli`)."""
    fq_td = f"{quote_ident(schema)}.`adn_tipodoc`"
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT `TDT_CODIGO` FROM {fq_td} ORDER BY `TDT_CODIGO` ASC")
            rows = cur.fetchall()
            codes = [str(r["TDT_CODIGO"]).strip() for r in rows if r.get("TDT_CODIGO")]
            if codes:
                return codes
    except pymysql.MySQLError:
        pass

    fq_d = f"{quote_ident(schema)}.`adn_doccli`"
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT DISTINCT `DCL_TDT_CODIGO` FROM {fq_d} ORDER BY `DCL_TDT_CODIGO` ASC"
            )
            return [str(r["DCL_TDT_CODIGO"]).strip() for r in cur.fetchall() if r.get("DCL_TDT_CODIGO")]
    except pymysql.MySQLError:
        return []


def _evaluate_formula_for_doc(
    conn: pymysql.Connection,
    branch_schema: str,
    suc_codigo: str,
    tipodoc_origen: str,
    numero_origen: str,
    formula: str,
) -> Optional[str]:
    """
    Evalúa la fórmula SQL en MariaDB usando `@Sucursal` y JOINs a
    `adn_vendedores` (`VEN_NOMBRE`) y `adn_clientes` (`CLT_NOMBRE`).
    """
    expr = (formula or "").strip()
    if not expr:
        return None
    b_fq = quote_ident(branch_schema)
    sql = f"""
        SELECT ({expr}) AS comentario_calculado
        FROM {b_fq}.`adn_doccli` d
        LEFT JOIN {b_fq}.`adn_vendedores` v ON v.`VEN_CODIGO` = d.`DCL_VEN_CODIGO`
        LEFT JOIN {b_fq}.`adn_clientes` c ON c.`CLT_CODIGO` = d.`DCL_CLT_CODIGO`
        WHERE d.`DCL_TDT_CODIGO` = %s AND d.`DCL_NUMERO` = %s
        LIMIT 1
    """
    with conn.cursor() as cur:
        cur.execute("SET @Sucursal = %s", (suc_codigo,))
        cur.execute(sql, (tipodoc_origen, numero_origen))
        row = cur.fetchone()
    if not row or row.get("comentario_calculado") is None:
        return None
    return str(row["comentario_calculado"])


def preview_formula(
    settings: Settings,
    suc_codigo: str,
    branch_schema: str,
    tipodoc_origen: str,
    formula: str,
) -> Tuple[bool, str]:
    """Prueba la fórmula SQL con un documento real de la sucursal (solo lectura)."""
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT `DCL_NUMERO` FROM {quote_ident(branch_schema)}.`adn_doccli` "
                f"WHERE `DCL_TDT_CODIGO` = %s ORDER BY `DCL_NUMERO` DESC LIMIT 1",
                (tipodoc_origen,),
            )
            sample = cur.fetchone()
        if not sample:
            return False, f"No hay documentos '{tipodoc_origen}' en '{branch_schema}' para probar la fórmula."
        num = str(sample["DCL_NUMERO"])
        val = _evaluate_formula_for_doc(conn, branch_schema, suc_codigo, tipodoc_origen, num, formula)
        return True, f"Muestra ({tipodoc_origen}:{num}):\n{val}"
    except Exception as exc:
        return False, f"Error evaluando fórmula SQL:\n{exc}"
    finally:
        conn.close()


def _get_last_master_numero(
    conn: pymysql.Connection, master_schema: str, tipodoc_dest: str
) -> Optional[str]:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT `DCL_NUMERO` FROM {quote_ident(master_schema)}.`adn_doccli` "
            f"WHERE `DCL_TDT_CODIGO` = %s "
            f"ORDER BY LENGTH(`DCL_NUMERO`) DESC, `DCL_NUMERO` DESC LIMIT 1",
            (tipodoc_dest,),
        )
        row = cur.fetchone()
    return str(row["DCL_NUMERO"]) if row and row.get("DCL_NUMERO") is not None else None


def discover_movcli_fk_mapping(
    conn: pymysql.Connection,
    inspector: SchemaInspector,
    schema: str,
) -> Optional[Tuple[str, str]]:
    """
    Descubre dinámicamente las columnas de `adn_movcli` que enlazan con
    `adn_doccli.(DCL_TDT_CODIGO, DCL_NUMERO)`.
    Retorna `(col_tipodoc, col_numero)` o `None` si la tabla/columnas no existen.
    """
    m_cols = inspector.get_columns(conn, schema, "adn_movcli")
    if not m_cols:
        return None

    col_tipodoc: Optional[str] = None
    col_numero: Optional[str] = None

    # 1. Buscar por Foreign Key real en information_schema
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COLUMN_NAME, REFERENCED_COLUMN_NAME
                FROM information_schema.KEY_COLUMN_USAGE
                WHERE TABLE_SCHEMA = %s
                  AND TABLE_NAME = 'adn_movcli'
                  AND REFERENCED_TABLE_NAME = 'adn_doccli'
                """,
                (schema,),
            )
            for r in cur.fetchall():
                ref = str(r.get("REFERENCED_COLUMN_NAME") or "").lower()
                col = str(r.get("COLUMN_NAME") or "")
                if ref == "dcl_tdt_codigo":
                    col_tipodoc = col
                elif ref == "dcl_numero":
                    col_numero = col
    except pymysql.MySQLError:
        pass

    if col_tipodoc and col_numero:
        return col_tipodoc, col_numero

    # 2. Fallback por convención de nombres ADN
    by_low = {c.name.lower(): c.name for c in m_cols}
    for cand in ("mcl_dcl_tdt_codigo", "mcl_tdt_codigo", "dcl_tdt_codigo"):
        if cand in by_low:
            col_tipodoc = by_low[cand]
            break
    for cand in ("mcl_dcl_numero", "mcl_numero", "dcl_numero"):
        if cand in by_low:
            col_numero = by_low[cand]
            break

    if col_tipodoc and col_numero:
        return col_tipodoc, col_numero
    return None


def _sync_movcli_for_doc(
    conn: pymysql.Connection,
    inspector: SchemaInspector,
    branch_schema: str,
    master_schema: str,
    fk_cols: Tuple[str, str],
    orig_tipodoc: str,
    orig_num: str,
    dest_tipodoc: str,
    dest_num: str,
) -> int:
    """
    Replica todos los registros de `adn_movcli` asociados a `(orig_tipodoc, orig_num)`
    remapeando las columnas de tipo de documento y número hacia `(dest_tipodoc, dest_num)`.
    """
    col_td, col_num = fk_cols
    src_cols = inspector.get_columns(conn, branch_schema, "adn_movcli")
    dst_cols = inspector.get_columns(conn, master_schema, "adn_movcli")
    dst_names = {c.name.lower() for c in dst_cols}
    common_cols = [
        c.name for c in src_cols if c.name.lower() in dst_names and not c.is_auto_increment
    ]
    if not common_cols:
        return 0

    b_fq = f"{quote_ident(branch_schema)}.`adn_movcli`"
    m_fq = f"{quote_ident(master_schema)}.`adn_movcli`"
    col_sql = ", ".join(quote_ident(c) for c in common_cols)
    placeholders = ", ".join(["%s"] * len(common_cols))

    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {col_sql} FROM {b_fq} WHERE {quote_ident(col_td)} = %s AND {quote_ident(col_num)} = %s",
            (orig_tipodoc, orig_num),
        )
        mov_rows = cur.fetchall()

    if not mov_rows:
        return 0

    col_td_low = col_td.lower()
    col_num_low = col_num.lower()
    batch_vals: List[List[Any]] = []
    for mrow in mov_rows:
        r_ci = {k.lower(): v for k, v in mrow.items()}
        vals: List[Any] = []
        for c in common_cols:
            cl = c.lower()
            if cl == col_td_low:
                vals.append(dest_tipodoc)
            elif cl == col_num_low:
                vals.append(dest_num)
            else:
                vals.append(r_ci.get(cl))
        batch_vals.append(vals)

    with conn.cursor() as cur:
        inserted = cur.executemany(
            f"INSERT IGNORE INTO {m_fq} ({col_sql}) VALUES ({placeholders})",
            batch_vals,
        )
    return int(inserted or 0)


def _lookup_mapped_doc(
    conn: pymysql.Connection,
    suc_codigo: str,
    orig_tipodoc: Optional[str],
    orig_numero: str,
) -> Optional[Tuple[str, str]]:
    """
    Busca en `adn_sync_doccli_map` el `(TIPODOC_DESTINO, NUMERO_DESTINO)` real en el Master.
    Si no se conoce `orig_tipodoc` (ej. solo `DCL_FACAFE`), busca por `(SUC_CODIGO, NUMERO_ORIGEN)`.
    """
    with conn.cursor() as cur:
        if orig_tipodoc:
            cur.execute(
                """
                SELECT `TIPODOC_DESTINO`, `NUMERO_DESTINO`
                FROM `adn_sync_doccli_map`
                WHERE `SUC_CODIGO` = %s
                  AND `TIPODOC_ORIGEN` = %s
                  AND `NUMERO_ORIGEN` = %s
                ORDER BY `SYNCED_AT` DESC
                LIMIT 1
                """,
                (suc_codigo, orig_tipodoc.strip().upper(), orig_numero.strip()),
            )
        else:
            cur.execute(
                """
                SELECT `TIPODOC_DESTINO`, `NUMERO_DESTINO`
                FROM `adn_sync_doccli_map`
                WHERE `SUC_CODIGO` = %s
                  AND `NUMERO_ORIGEN` = %s
                ORDER BY `SYNCED_AT` DESC
                LIMIT 1
                """,
                (suc_codigo, orig_numero.strip()),
            )
        row = cur.fetchone()
    if not row:
        return None
    return str(row["TIPODOC_DESTINO"]), str(row["NUMERO_DESTINO"])


def remap_origin_references(
    doc_ci: Dict[str, Any],
    lookup_fn: Callable[[Optional[str], str], Optional[Tuple[str, str]]],
) -> Tuple[Dict[str, str], Optional[str]]:
    """
    Remapea referencias de documentos afectados (devoluciones / notas de crédito)
    usando el mapa `adn_sync_doccli_map`:
      - `DCL_TDT_ORIGEN` : tipo origen (ej. 'NEN' -> 'NEND')
      - `DCL_ORIGENNUM`  : 'TIPO:NUMERO' (ej. 'NEN:0000000042' -> 'NEND:0000000001')
      - `DCL_FACAFE`     : número afectado en docs financieros (ej. '0000000042' -> '0000000001')

    Retorna `(overrides_dict, missing_parent_reason)`.
    Si un documento origen aún no existe en `adn_sync_doccli_map`, retorna `missing_parent_reason`
    para evitar insertar devoluciones huérfanas.
    """
    raw_tdt = str(doc_ci.get("dcl_tdt_origen") or "").strip()
    raw_onum = str(doc_ci.get("dcl_origennum") or "").strip()
    raw_fac = str(doc_ci.get("dcl_facafe") or "").strip()

    if not raw_tdt and not raw_onum and not raw_fac:
        return {}, None

    overrides: Dict[str, str] = {}
    tdt_tokens = [t.strip().upper() for t in raw_tdt.split(",") if t.strip()]
    primary_tdt = tdt_tokens[0] if tdt_tokens else None
    mapped_tdts: List[str] = []
    mapped_num_by_orig: Dict[str, str] = {}

    # 1. DCL_ORIGENNUM con formato TIPO:NUMERO (soporta múltiples separados por coma)
    if raw_onum:
        new_onums: List[str] = []
        for token in [x.strip() for x in raw_onum.split(",") if x.strip()]:
            if ":" in token:
                t_part, n_part = token.split(":", 1)
                t_orig = t_part.strip().upper()
                n_orig = n_part.strip()
            else:
                t_orig = primary_tdt
                n_orig = token
            hit = lookup_fn(t_orig, n_orig)
            if hit is None:
                return {}, f"Esperando doc. origen en Master: {t_orig or '?'}:{n_orig}"
            dest_t, dest_n = hit
            new_onums.append(f"{dest_t}:{dest_n}")
            mapped_num_by_orig[n_orig] = dest_n
            if dest_t not in mapped_tdts:
                mapped_tdts.append(dest_t)
        overrides["dcl_origennum"] = ",".join(new_onums)

    # 2. DCL_FACAFE (número afectado en documentos financieros sin inventario)
    if raw_fac:
        new_facs: List[str] = []
        for f_tok in [x.strip() for x in raw_fac.split(",") if x.strip()]:
            if f_tok in mapped_num_by_orig:
                new_facs.append(mapped_num_by_orig[f_tok])
                continue
            hit = lookup_fn(primary_tdt, f_tok)
            if hit is None:
                return {}, f"Esperando doc. afectado (DCL_FACAFE) en Master: {primary_tdt or '?'}:{f_tok}"
            dest_t, dest_n = hit
            new_facs.append(dest_n)
            if dest_t not in mapped_tdts:
                mapped_tdts.append(dest_t)
        overrides["dcl_facafe"] = ",".join(new_facs)

    # 3. DCL_TDT_ORIGEN (si se lograron mapear tipos destino)
    if raw_tdt and mapped_tdts:
        overrides["dcl_tdt_origen"] = ",".join(mapped_tdts)

    return overrides, None


def sync_doccli_rules(
    settings: Settings,
    rule_ids: Optional[Sequence[int]] = None,
    dry_run: bool = False,
    progress_callback: Optional[DocProgressCallback] = None,
) -> Dict[str, Any]:
    """
    Sincroniza `adn_doccli` (y sus movimientos asociados `adn_movcli` si existen)
    desde las sucursales hacia el maestro según las reglas activas.
    Evita duplicados usando `adn_sync_doccli_map`.
    Remapea automáticamente referencias de devoluciones/NC (`DCL_TDT_ORIGEN`,
    `DCL_ORIGENNUM`, `DCL_FACAFE`) al correlativo real del Master.
    """
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=False)
    inspector = SchemaInspector()
    master = settings.db_source_schema
    summary: Dict[str, Any] = {
        "rules": 0,
        "pending": 0,
        "synced": 0,
        "movcli_synced": 0,
        "waiting_parent": 0,
        "errors": 0,
        "details": [],
    }
    try:
        rules = list_doccli_rules(conn, only_active=True)
        if rule_ids:
            wanted = {int(i) for i in rule_ids}
            rules = [r for r in rules if r.regla_id in wanted]

        summary["rules"] = len(rules)
        if not rules:
            if progress_callback:
                progress_callback(1.0, "No hay reglas activas de Documentos / CXC.")
            return summary

        all_rules_by_key: Dict[Tuple[str, str], DocCliRule] = {
            (r.suc_codigo.upper(), r.tipodoc_origen.upper()): r for r in rules
        }
        for r_idx, rule in enumerate(rules, start=1):
            base_pct = (r_idx - 1) / len(rules)
            if progress_callback:
                progress_callback(
                    base_pct,
                    f"Analizando {rule.suc_codigo}: {rule.tipodoc_origen} → {rule.tipodoc_destino}...",
                )

            # Columnas comunes entre sucursal y maestro (sin AUTO_INCREMENT)
            src_cols = inspector.get_columns(conn, rule.schema_origen, "adn_doccli")
            dst_cols = inspector.get_columns(conn, master, "adn_doccli")
            dst_names = {c.name.lower() for c in dst_cols}
            common_cols = [
                c.name
                for c in src_cols
                if c.name.lower() in dst_names and not c.is_auto_increment
            ]
            if not common_cols:
                summary["errors"] += 1
                summary["details"].append(
                    f"{rule.suc_codigo} {rule.tipodoc_origen}->{rule.tipodoc_destino}: sin columnas comunes en adn_doccli"
                )
                continue

            # Buscar documentos de ese tipo aún no sincronizados en adn_sync_doccli_map
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT d.*
                    FROM {quote_ident(rule.schema_origen)}.`adn_doccli` d
                    WHERE d.`DCL_TDT_CODIGO` = %s
                      AND NOT EXISTS (
                        SELECT 1
                        FROM `adn_sync_doccli_map` m
                        WHERE m.`SUC_CODIGO` = %s
                          AND m.`TIPODOC_ORIGEN` = d.`DCL_TDT_CODIGO`
                          AND m.`NUMERO_ORIGEN` = d.`DCL_NUMERO`
                          AND m.`TIPODOC_DESTINO` = %s
                      )
                    ORDER BY d.`DCL_NUMERO` ASC
                    """,
                    (rule.tipodoc_origen, rule.suc_codigo, rule.tipodoc_destino),
                )
                pending_docs = cur.fetchall()

            summary["pending"] += len(pending_docs)
            if dry_run or not pending_docs:
                summary["details"].append(
                    f"{rule.suc_codigo} {rule.tipodoc_origen}→{rule.tipodoc_destino} ({rule.modo_numero}): {len(pending_docs)} pendientes"
                )
                continue

            last_master_num = (
                _get_last_master_numero(conn, master, rule.tipodoc_destino)
                if rule.modo_numero == "CORRELATIVO_MASTER"
                else None
            )

            col_sql = ", ".join(quote_ident(c) for c in common_cols)
            placeholders = ", ".join(["%s"] * len(common_cols))
            insert_sql = (
                f"INSERT IGNORE INTO {quote_ident(master)}.`adn_doccli` ({col_sql}) "
                f"VALUES ({placeholders})"
            )

            synced_rule = 0
            movcli_rule = 0
            waiting_rule = 0
            movcli_fk = discover_movcli_fk_mapping(conn, inspector, rule.schema_origen)
            # Procesar primero documentos raíz (sin referencia origen) y luego devoluciones/NC
            pending_docs.sort(
                key=lambda row: (
                    1 if (
                        str(row.get("DCL_TDT_ORIGEN") or "").strip()
                        or str(row.get("DCL_ORIGENNUM") or "").strip()
                        or str(row.get("DCL_FACAFE") or "").strip()
                    ) else 0,
                    str(row.get("DCL_NUMERO") or ""),
                )
            )
            for d_idx, doc in enumerate(pending_docs, start=1):
                doc_ci = {k.lower(): v for k, v in doc.items()}
                orig_num = str(doc_ci.get("dcl_numero") or "")

                # Verificar si la regla del documento padre restringe/transforma tipos de devolución
                effective_dest_tipodoc = rule.tipodoc_destino
                raw_parent_tdt = str(doc_ci.get("dcl_tdt_origen") or "").strip().upper()
                if raw_parent_tdt:
                    parent_tdts = [t.strip() for t in raw_parent_tdt.split(",") if t.strip()]
                    blocked_by_rule = False
                    for p_tdt in parent_tdts:
                        p_rule = all_rules_by_key.get((rule.suc_codigo.upper(), p_tdt))
                        if p_rule and p_rule.tipodoc_devolucion_permitidos.strip():
                            dev_map = parse_dev_transform_map(p_rule.tipodoc_devolucion_permitidos)
                            cur_dev = rule.tipodoc_origen.upper()
                            if dev_map and cur_dev not in dev_map:
                                summary["details"].append(
                                    f"Omitida {rule.suc_codigo} {rule.tipodoc_origen}:{orig_num} "
                                    f"(no permitida para {p_tdt}; permitidas: {','.join(sorted(dev_map.keys()))})"
                                )
                                blocked_by_rule = True
                                break
                            if dev_map.get(cur_dev):
                                effective_dest_tipodoc = dev_map[cur_dev]
                    if blocked_by_rule:
                        continue

                # Remapear referencias de devolución/NC usando adn_sync_doccli_map
                ref_overrides, missing_reason = remap_origin_references(
                    doc_ci,
                    lambda t_o, n_o, sc=rule.suc_codigo: _lookup_mapped_doc(conn, sc, t_o, n_o),
                )
                if missing_reason is not None:
                    waiting_rule += 1
                    summary["waiting_parent"] += 1
                    summary["details"].append(
                        f"En espera {rule.suc_codigo} {rule.tipodoc_origen}:{orig_num} ({missing_reason})"
                    )
                    continue

                if rule.modo_numero == "CORRELATIVO_MASTER":
                    dest_num = increment_correlativo(last_master_num)
                    last_master_num = dest_num
                else:
                    dest_num = orig_num

                # Calcular comentario si se configuró campo + fórmula
                comment_val: Optional[str] = None
                if rule.campo_comentario and rule.formula_comentario:
                    comment_val = _evaluate_formula_for_doc(
                        conn,
                        rule.schema_origen,
                        rule.suc_codigo,
                        rule.tipodoc_origen,
                        orig_num,
                        rule.formula_comentario,
                    )

                vals: List[Any] = []
                for c in common_cols:
                    cl = c.lower()
                    if cl == "dcl_tdt_codigo":
                        vals.append(effective_dest_tipodoc)
                    elif cl == "dcl_numero":
                        vals.append(dest_num)
                    elif cl in ref_overrides:
                        vals.append(ref_overrides[cl])
                    elif rule.campo_comentario and cl == rule.campo_comentario.lower() and comment_val is not None:
                        vals.append(comment_val)
                    else:
                        vals.append(doc_ci.get(cl))

                try:
                    with conn.cursor() as cur:
                        cur.execute(insert_sql, vals)
                        cur.execute(
                            """
                            INSERT IGNORE INTO `adn_sync_doccli_map`
                              (SUC_CODIGO, TIPODOC_ORIGEN, NUMERO_ORIGEN, TIPODOC_DESTINO, NUMERO_DESTINO)
                            VALUES (%s, %s, %s, %s, %s)
                            """,
                            (rule.suc_codigo, rule.tipodoc_origen, orig_num, effective_dest_tipodoc, dest_num),
                        )
                    if movcli_fk is not None:
                        m_cnt = _sync_movcli_for_doc(
                            conn=conn,
                            inspector=inspector,
                            branch_schema=rule.schema_origen,
                            master_schema=master,
                            fk_cols=movcli_fk,
                            orig_tipodoc=rule.tipodoc_origen,
                            orig_num=orig_num,
                            dest_tipodoc=effective_dest_tipodoc,
                            dest_num=dest_num,
                        )
                        movcli_rule += m_cnt
                        summary["movcli_synced"] += m_cnt
                    conn.commit()
                    synced_rule += 1
                    summary["synced"] += 1
                except Exception as exc:
                    conn.rollback()
                    summary["errors"] += 1
                    summary["details"].append(
                        f"Error {rule.suc_codigo} {rule.tipodoc_origen}:{orig_num} → {exc}"
                    )

                if progress_callback and (d_idx % 5 == 0 or d_idx == len(pending_docs)):
                    pct = base_pct + (d_idx / len(pending_docs)) / len(rules)
                    progress_callback(
                        pct,
                        f"{rule.suc_codigo} {rule.tipodoc_origen}→{rule.tipodoc_destino}: "
                        f"{d_idx}/{len(pending_docs)} docs · {movcli_rule} movcli (último={dest_num})",
                    )

            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE adn_sync_doccli_reglas SET ULTIMO_SYNC_AT = NOW() WHERE REGLA_ID = %s",
                    (rule.regla_id,),
                )
            conn.commit()
            summary["details"].append(
                f"{rule.suc_codigo} {rule.tipodoc_origen}→{rule.tipodoc_destino}: "
                f"{synced_rule}/{len(pending_docs)} doccli, {movcli_rule} movcli"
            )

        if progress_callback:
            wait_txt = f" · {summary['waiting_parent']} esperando origen" if summary["waiting_parent"] else ""
            progress_callback(
                1.0,
                f"Finalizado: {summary['synced']} doccli · {summary['movcli_synced']} movcli{wait_txt} | "
                f"{summary['pending']} pendientes | {summary['errors']} errores",
            )
        return summary
    finally:
        conn.close()
