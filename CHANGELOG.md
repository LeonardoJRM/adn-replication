# Changelog

Todos los cambios relevantes de **ADN Replication Control Center** se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y este proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [1.0.10] - 2026-12-29

### Mejorado
- **Campos y columnas separadas para `DEV Origen` y `DEV Destino` en `Documentos / CXC`:**
  - En la tabla de reglas, la columna única `Dev. Permitidas` se reemplazó por **`DEV Origen`** y **`DEV Destino`**.
  - En el formulario de edición, ahora se configuran por separado con el mismo patrón que el documento principal: selector desplegable + botón modal **`☑`** desde `adn_tipodoc` (sucursal para `DEV Origen`, Master para `DEV Destino`).
  - La **Fórmula SQL** ahora ocupa todo el ancho en su propia fila para mejor lectura.
  - Se mantiene compatibilidad total con el almacenamiento interno en `TIPODOC_DEVOLUCION_PERMITIDOS` (`DEVN:DEVND`) y la auto-creación de la regla compañera.

## [1.0.9] - 2026-12-29

### Agregado
- **Regla explícita de transformación de devoluciones (`DEVN:DEVND`):** el campo **`Devolución origen:destino`** ahora acepta mapeos explícitos (ej. `DEVN:DEVND,DEV:DEVD` o `DEVN->DEVND`), además de códigos simples (`DEVN`).
- **Auto-creación de regla compañera:** al guardar `NEN → NEND` con `DEVN:DEVND`, se crea/actualiza automáticamente la regla visible **`DEVN → DEVND`** heredando modo de numeración y fórmula de comentario.
- En tiempo de ejecución, `DCL_TDT_CODIGO`, `adn_movcli` y `adn_sync_doccli_map` usan el tipo destino explícito de la devolución (`DEVND`).

## [1.0.8] - 2026-12-29

### Agregado
- **Delimitación de tipos de devolución permitidos por regla (`TIPODOC_DEVOLUCION_PERMITIDOS`):** en **`Documentos / CXC`**, cada regla (ej. `ADN001 · NEN → NEND`) ahora permite definir qué tipos de devolución acepta (ej. `DEV,DEVN` usando el mismo selector modal **`☑`**, o vacío/`*` para permitir cualquiera).
- Migración automática segura de la columna `TIPODOC_DEVOLUCION_PERMITIDOS` en instalaciones existentes (`ensure_doccli_columns` y `bootstrap_db.py`).
- Si una devolución referencia un documento cuya regla restringe otros tipos, se omite y se deja registrado en el resumen.

## [1.0.7] - 2026-12-29

### Agregado
- **Remapeo automático de devoluciones y documentos afectados en `Documentos / CXC`:** al trasladar una devolución o nota de crédito al Master, se consulta `adn_sync_doccli_map` para traducir al nuevo tipo y correlativo del Master:
  - `DCL_TDT_ORIGEN` (ej. `NEN` → `NEND`).
  - `DCL_ORIGENNUM` con formato `TIPO:NUMERO` (ej. `NEN:0000000042` → `NEND:0000000001`, soportando listas separadas por coma).
  - `DCL_FACAFE` en documentos financieros sin inventario (ej. `0000000042` → `0000000001`).
- **Protección contra devoluciones huérfanas:** primero se procesan los documentos raíz y, si una devolución referencia un documento que aún no existe en `adn_sync_doccli_map`, queda en espera para el siguiente ciclo.

## [1.0.6] - 2026-12-29

### Agregado
- **Sincronización automática periódica de `Documentos / CXC`:** switch **`Sync automático CXC`** y selector de intervalo (**`30s`**, **`1m`**, **`5m`**, **`15m`** o personalizado) en la pestaña **`Documentos / CXC`**.
- Ejecución en segundo plano integrada en el worker y Servicio de Windows vía `adn_sync_config` (`DOCCLI_AUTO_SYNC`, `DOCCLI_INTERVAL_SEC`) sin reiniciar el servicio.

## [1.0.5] - 2026-12-28

### Agregado
- **Edición masiva (selección múltiple) en `Evaluación Autónoma` (`Cadencia y Tablas`):** ahora puedes seleccionar varias tablas con `Ctrl+Clic`, `Shift+Clic` o `Ctrl+A` y modificar en bloque su **intervalo de sincronización** (campo o presets `5s`, `30s`, `1m`, `5m`, `15m`), estado **Activar / Pausar**, **Baseline** y **Política DELETE** (`QUARANTINE` / `ALLOW_DELETE` / `IGNORE`).
- Contador visual de tablas seleccionadas y preservación automática de la selección tras aplicar cambios.

## [1.0.4] - 2026-12-28

### Cambiado
- **Máscara inicial de `DCL_NUMERO` en `CORRELATIVO_MASTER`:** cuando no existe un documento previo en el Master para un tipo de documento, el correlativo ahora inicia en **`0000000001`** (10 dígitos) en lugar de `00000001` (8 dígitos).

## [1.0.3] - 2026-12-28

### Agregado
- **Replicación automática de `adn_movcli` junto con `adn_doccli`:** en **`Documentos / CXC`**, cada documento sincronizado detecta dinámicamente sus movimientos en `adn_movcli` (por Foreign Key real en `information_schema` o convención `MCL_DCL_TDT_CODIGO`/`MCL_DCL_NUMERO`), remapea el tipo de documento y número destino (incluyendo `CORRELATIVO_MASTER`) y los inserta en la misma transacción con `INSERT IGNORE`.
- El resumen y la barra de progreso de **`Documentos / CXC`** ahora reportan por separado la cantidad de registros `doccli` y `movcli` sincronizados.

## [1.0.2] - 2026-12-28

### Agregado
- **Modal personalizado de actualización con renderizado Markdown:** reemplaza el diálogo nativo de Windows por una ventana oscura acorde al diseño de la app que formatea correctamente títulos (`#`, `##`, `###`), **negritas**, *cursivas*, `` `código` `` en monospace, viñetas (`•`) y separadores sin truncar las notas de la Release.
- Botón **`Ver en GitHub`** además de **`Descargar e instalar ahora`** y **`Más tarde`**.

## [1.0.1] - 2026-12-28

### Agregado
- **Selector modal con checkboxes en `Documentos / CXC`:** botón **`☑`** junto a *Tipo doc. origen* y *Tipo destino* para elegir tipos de documento desde `adn_tipodoc` mostrando `CÓDIGO — DESCRIPCIÓN`.
- **Buscador en vivo** por código o descripción dentro del popup, con botones rápidos **`Todos`** / **`Ninguno`** y pre-marcado automático de códigos ya escritos.

### Cambiado
- Actualizada la versión del ejecutable (`worker/__init__.py`) y del instalador Inno Setup (`installer/ADNReplicationSetup.iss`) a **`1.0.1`**.

## [1.0.0] - 2026-12-28

### Agregado
- **Motor autónomo sin triggers:** detección híbrida mediante `CHECKSUM TABLE` + snapshots locales de hashes en SQLite (`WAL`) con *baseline* silencioso en el primer arranque.
- **Estado híbrido:** tablas de control embebidas (`bootstrap_db.py`, 9 tablas) con botón **`Crear / Verificar Tablas`** y flag `--init-db`.
- **Configuración dinámica por sucursal (`adn_sucursal_tablas_sync`):** cada sucursal elige sus propias tablas a replicar y qué herencia Foreign Key transmitir.
- **Resolvedor dinámico de Foreign Keys (`worker/fk_resolver.py`):** auto-sincroniza catálogos padre en orden ancestral y cura errores `1452` en tiempo real sin desactivar FKs.
- **Enrutamiento selectivo de clientes y vendedores (`worker/routing.py`):** soporte de `adn_sincro_external`, `CLT_EMP_ASOCIADAS`, `VEN_ID_ENTERPRISE_EXTERNAL` y switch **`Sincronización Sucursales External`** (correlación con `adn_vendedores` y `adn_clirutas`).
- **Política `DELETE` configurable por tabla:** `QUARANTINE` (por defecto), `ALLOW_DELETE` e `IGNORE`.
- **Sección `Documentos / CXC` (`worker/doccli_sync.py`):** sincronización `adn_doccli` sucursal → maestro, soporte de múltiples tipos separados por coma, modo `COPIA_ORIGEN` / `CORRELATIVO_MASTER`, mapa idempotente y fórmulas SQL dinámicas con `@Sucursal`, `VEN_NOMBRE` y `CLT_NOMBRE`.
- **Replicación forzada `Sitio A → Sitio B`** con barras de progreso en porcentaje.
- **Monitor BD (`worker/db_monitor.py`):** usuarios conectados, sesiones activas, consultas lentas, `PROCESSLIST` completo y detención controlada de procesos.
- **Auditoría SQL completa en logs:** sentencias `SQL>` completas sin truncado, saltos de línea legibles, filtro (`Todos` / `Solo SQL` / `Errores / Warn`) y lectura de `adn_service.log`.
- **Interfaz gráfica moderna Dark Mode (`gui/app.py`):** diseño adaptable con reflow automático, sidebar colapsable (`≡`), tarjetas KPI clicables con drill-down e icono oficial (`assets/adn_sync.ico`).
- **Empaquetado y distribución:** Servicio nativo de Windows, build PyInstaller (`scripts/build_exe.ps1`), instalador Inno Setup 6 (`scripts/build_installer.ps1`), verificador de actualizaciones contra GitHub Releases (`worker/updater.py`) y workflow de Release automático (`.github/workflows/release.yml`).
