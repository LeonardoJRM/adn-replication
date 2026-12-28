# Arquitectura y Hallazgos Reales (MariaDB 10.3.23)

## 1. Arquitectura autónoma sin triggers (v2)
El servicio no depende de triggers en `ADN`:
1. **Compuerta rápida (`CHECKSUM TABLE`):** en cada ciclo evalúa las tablas cuyo intervalo venció (5–10s entidades críticas, 30s catálogos base). Si el checksum no cambió, no escanea filas ni escribe nada.
2. **Estado híbrido:**
   - **SQLite local (`data/adn_snapshots.sqlite`):** almacena `(table_name, pk_hash) -> (pk_json, row_hash)` en modo WAL, junto con cadencias e interruptores por tabla editables desde la GUI.
   - **MariaDB `adn`:** mantiene solo tablas livianas de control (`adn_sucursales_sync`, `adn_sync_outbox`, `adn_sync_estado_sucursal`, `adn_sync_delete_audit`, `adn_sync_config`, `adn_sync_drift_log`).
3. **Primer arranque (baseline silencioso):** si una tabla aún no tiene snapshot en SQLite, guarda sus hashes actuales sin sobrescribir sucursales masivamente.
4. **Auto-sanación periódica:** cada `DEEP_AUDIT_INTERVAL_SEC` (900s por defecto), ejecuta `reconcile.py` para detectar drift local en sucursales y, si `AUTO_HEAL_ENABLED=1`, repara `I`/`U` desde `ADN` (nunca borra).
5. **Triggers opcionales:** `sql/02_triggers_master.sql` y `scripts/generate_triggers.py` permanecen disponibles solo como fallback opcional (`--no-autonomous`).

## 2. Entorno base verificado
- **Motor:** `10.3.23-MariaDB`
- **SQL Mode:** `STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION`
- **Charset / Collation de `adn`:** `latin1` / `latin1_swedish_ci`
- Por compatibilidad y para evitar `Illegal mix of collations`, todas las tablas de control (`adn_sucursales_sync`, `adn_sync_outbox`, `adn_sync_estado_sucursal`, `adn_sync_delete_audit`, `adn_sync_config`, `adn_sync_drift_log`) usan `latin1` / `latin1_swedish_ci` y columnas `LONGTEXT` con `CHECK (JSON_VALID(...))`.

## 2. Orden topológico corregido por FKs reales
En la inspección de `information_schema.KEY_COLUMN_USAGE` se detectó que `adn_undagru` referencia a `adn_productos` (`UGR_PDT_CODIGO -> PDT_CODIGO`). Por ello, el orden seguro real es:

1. `adn_marcas` (`PK: MAR_CODIGO`)
2. `adn_departamentos` (`PK: DEP_CODIGO`)
3. `adn_categorias` (`PK: CAT_CODIGO`)
4. `adn_grupos` (`PK: GPO_CODIGO`)
5. `adn_clientes` (`PK: CLT_CODIGO`)
6. `adn_proveedores` (`PK: PVD_CODIGO`)
7. `adn_productos` (`PK: PDT_CODIGO`, excluye `PDT_ID` AUTO_INCREMENT UNIQUE)
8. `adn_undagru` (`PK: UGR_PDT_CODIGO, UGR_UND_ID`)
9. `adn_undprod` (`PK: UPP_PDT_CODIGO`)
10. `adn_undmulti` (`PK: mul_ugr_pdt_codigo, mul_ugr_und_id, mul_multiplo`)
11. `adn_barras` (`UK: BAR_BARRA`)
12. `adn_ubicaprod` (`PK: UBI_ID` — **AUTO_INCREMENT**)

## 3. Hallazgos críticos y mitigaciones
1. **`adn_productos.PDT_ID` (`AUTO_INCREMENT` UNIQUE):** excluido automáticamente por `SchemaInspector` al insertar/actualizar en sucursales, evitando colisiones de IDs locales.
2. **`adn_ubicaprod.UBI_ID` (sin clave natural única):** actualmente su única clave es `UBI_ID` (`AUTO_INCREMENT`). Antes de activar replicación masiva de `adn_ubicaprod`, conviene revisar `SHOW CREATE TABLE adn_ubicaprod` para confirmar si existe una clave natural compuesta (ej. producto + almacén/ubicación) y actualizar `PK_MAP` en `worker/metadata.py`.
3. **FKs externas:** varias tablas (`adn_grupos`, `adn_clientes`, `adn_proveedores`, `adn_productos`, `adn_undagru`, `adn_undprod`) tienen FKs hacia tablas auxiliares (`adn_cuentas`, `adn_unidadmed`, `adn_tipoiva`, etc.). Esos catálogos deben existir con los mismos códigos en cada sucursal.
4. **Política `DELETE`:** nunca se ejecuta borrado físico ciego en sucursales. El trigger `AFTER DELETE` registra el evento como `CUARENTENA` y lo envía a `adn_sync_delete_audit` para revisión humana desde la GUI o SQL.
5. **Protección contra ediciones locales y ecos:** los scripts generados por `scripts/generate_branch_guards.py` bloquean `INSERT`/`UPDATE`/`DELETE` manuales en sucursales (`SIGNAL SQLSTATE '45000'`), permitiendo únicamente la sesión del worker (`@ADN_SYNC_BYPASS = 1`).
