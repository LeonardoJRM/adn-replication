# adn-replication

Sistema autónomo de replicación dinámica **sin triggers** desde `adn` (maestro) hacia sucursales operativas (`adn001`, `adn002`, `adn003`, ...) en la misma instancia **MariaDB 10.3.23** (`latin1`), con:

- **Detección autónoma sin triggers:** compuerta rápida `CHECKSUM TABLE` + comparación de hashes por fila únicamente en las tablas que cambiaron.
- **Estado híbrido:** tablas livianas de control/auditoría en MariaDB `adn` + caché rápido de snapshots de hashes en **SQLite local** junto al `.exe`.
- **Primer arranque seguro:** *baseline* silencioso en SQLite (no sobrescribe masivamente sucursales).
- **Cadencia escalonada configurable desde la GUI:** 5s–10s entidades críticas, 30s catálogos base y auditoría profunda/auto-sanación cada 15 min.
- **Aislamiento de fallos por sucursal** (`adn_sync_estado_sucursal`) y reintentos con *backoff*.
- **Orden topológico corregido** según las Foreign Keys reales (`adn_undagru` después de `adn_productos`).
- **Exclusión automática de `AUTO_INCREMENT`** (`PDT_ID`) para evitar colisiones.
- **Cuarentena obligatoria para `DELETE`** (`adn_sync_delete_audit`).
- **Interfaz gráfica moderna (Dark Mode)** + **Servicio de Windows** compilables en un único `ADNReplication.exe`.

*(Los scripts de triggers en `sql/02_triggers_master.sql` y `scripts/generate_triggers.py` se conservan solo como alternativa opcional heredada; el motor funciona sin ellos por defecto.)*

## Estructura del repositorio
```text
adn-replication/
├── adn_sync.py                       # Entrypoint unificado (GUI / CLI / Servicio Windows)
├── requirements.txt
├── .env.example
├── gui/
│   └── app.py                        # Dashboard moderno con CustomTkinter
├── worker/
│   ├── config.py                     # Configuración (.env) compatible con .exe
│   ├── db.py                         # Conexiones PyMySQL (latin1 + bypass guard)
│   ├── logger.py                     # Logging JSON rotativo + buffer en vivo para GUI
│   ├── metadata.py                   # Las 12 tablas, PK_MAP real y orden topológico
│   ├── schema_inspector.py           # Lectura dinámica de information_schema.COLUMNS
│   ├── worker_sync.py                # Motor de replicación aislado por sucursal
│   ├── reconcile.py                  # Verificación de drift (conteos/MD5) y reconciliación
│   └── windows_service.py            # Servicio nativo de Windows (pywin32 / sc.exe)
├── sql/
│   ├── 01_control_tables.sql         # Tablas de control + semilla piloto ADN001/ADN002
│   ├── 02_triggers_master.sql        # Triggers generados para las 12 tablas maestras
│   ├── 02_branch_protection_template.sql
│   └── 03_users_grants_template.sql  # Usuario mínimo privilegio (sin DELETE en destino)
├── scripts/
│   ├── generate_triggers.py          # Generador idempotente de triggers del maestro
│   ├── generate_branch_guards.py     # Generador de guards anti-edición para ADNxxx
│   ├── reconcile.py                  # CLI de drift/reconciliación
│   ├── build_exe.ps1                 # Build PyInstaller -> dist\ADNReplication.exe
│   └── adn-replication.service       # Plantilla systemd (Linux opcional)
└── docs/
    ├── architecture.md
    └── windows_service_and_exe.md
```

## Despliegue piloto recomendado (`ADN001` / `ADN002`)
1. Copiar `.env.example` → `.env` y completar credenciales.
2. Ejecutar en MariaDB:
   - `sql/01_control_tables.sql`
   - `sql/03_users_grants_template.sql` (ajustando contraseña)
   - `sql/02_triggers_master.sql` (iniciar con `AFTER INSERT` y luego evolucionar a `--include-update`)
3. Generar y aplicar guards en sucursal piloto:
   ```powershell
   python scripts/generate_branch_guards.py adn001
   python scripts/generate_branch_guards.py adn002
   ```
4. Probar sin escribir:
   ```powershell
   python adn_sync.py --dry-run --once
   ```
5. Ejecutar la GUI (`python adn_sync.py`) o compilar el ejecutable (`scripts\build_exe.ps1`).
6. Verificar drift antes de activar `ADN003` y el resto de sucursales:
   ```powershell
   python scripts/reconcile.py --branches ADN001,ADN002
   ```

## Documentación adicional
- [docs/architecture.md](docs/architecture.md)
- [docs/windows_service_and_exe.md](docs/windows_service_and_exe.md)
