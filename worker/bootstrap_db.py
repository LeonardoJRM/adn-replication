"""
Aprovisionamiento automático e idempotente de las tablas de control
de `adn-replication` en MariaDB 10.3 (`latin1` / `latin1_swedish_ci`).

Embebido en Python para funcionar igual desde código fuente o desde
`ADNReplication.exe` (PyInstaller single-file) sin depender de archivos externos.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from worker.config import Settings
from worker.db import connect_mariadb, quote_ident

CONTROL_TABLE_NAMES: List[str] = [
    "adn_sucursales_sync",
    "adn_sucursal_tablas_sync",
    "adn_sync_outbox",
    "adn_sync_estado_sucursal",
    "adn_sync_delete_audit",
    "adn_sync_config",
    "adn_sync_drift_log",
    "adn_sync_doccli_reglas",
    "adn_sync_doccli_map",
]

DDL_STATEMENTS: List[str] = [
    """
    CREATE TABLE IF NOT EXISTS `adn_sucursales_sync` (
      `SUC_CODIGO`        VARCHAR(32)  NOT NULL,
      `SCHEMA_DESTINO`    VARCHAR(64)  NOT NULL,
      `DESCRIPCION`       VARCHAR(120) NULL DEFAULT NULL,
      `ACTIVO`            TINYINT(1)   NOT NULL DEFAULT 1,
      `MODO_PILOTO`       TINYINT(1)   NOT NULL DEFAULT 1,
      `PAUSADO_MANUAL`    TINYINT(1)   NOT NULL DEFAULT 0,
      `PRIORIDAD`         INT          NOT NULL DEFAULT 100,
      `MAX_REINTENTOS`    INT          NOT NULL DEFAULT 10,
      `BLOQUEAR_UPDATE`   TINYINT(1)   NOT NULL DEFAULT 0,
      `ULTIMO_EVENTO_OK`  BIGINT       NULL DEFAULT NULL,
      `ULTIMO_SYNC_AT`    DATETIME     NULL DEFAULT NULL,
      `ULTIMO_ERROR`      TEXT         NULL DEFAULT NULL,
      `ULTIMO_ERROR_AT`   DATETIME     NULL DEFAULT NULL,
      `CREATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      `UPDATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      PRIMARY KEY (`SUC_CODIGO`),
      UNIQUE KEY `UK_SCHEMA_DESTINO` (`SCHEMA_DESTINO`),
      KEY `IDX_ACTIVO_PRIO` (`ACTIVO`, `PAUSADO_MANUAL`, `PRIORIDAD`)
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sucursal_tablas_sync` (
      `SUC_CODIGO`        VARCHAR(32)  NOT NULL,
      `TABLA`             VARCHAR(64)  NOT NULL,
      `ACTIVA`            TINYINT(1)   NOT NULL DEFAULT 1,
      `ES_HERENCIA_FK`    TINYINT(1)   NOT NULL DEFAULT 0,
      `REQUERIDA_POR`     VARCHAR(255) NULL DEFAULT NULL,
      `INTERVALO_SEC`     INT          NOT NULL DEFAULT 5,
      `ORDEN_TOPOLOGICO`  SMALLINT     NOT NULL DEFAULT 100,
      `UPDATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      PRIMARY KEY (`SUC_CODIGO`, `TABLA`),
      KEY `IDX_SUC_TABLA_ACT` (`SUC_CODIGO`, `ACTIVA`),
      CONSTRAINT `FK_SUC_TABLAS_SUC`
        FOREIGN KEY (`SUC_CODIGO`) REFERENCES `adn_sucursales_sync` (`SUC_CODIGO`)
        ON DELETE CASCADE ON UPDATE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_outbox` (
      `EVENTO_ID`         BIGINT       NOT NULL AUTO_INCREMENT,
      `TABLA`             VARCHAR(64)  NOT NULL,
      `OPERACION`         CHAR(1)      NOT NULL,
      `PK_JSON`           LONGTEXT     NOT NULL,
      `PAYLOAD_JSON`      LONGTEXT     NULL DEFAULT NULL,
      `ORDEN_TOPOLOGICO`  SMALLINT     NOT NULL DEFAULT 100,
      `ORIGEN_USUARIO`    VARCHAR(128) NULL DEFAULT NULL,
      `ESTADO_GLOBAL`     ENUM('PENDIENTE','PARCIAL','COMPLETADO','CUARENTENA','ERROR_FATAL')
                          NOT NULL DEFAULT 'PENDIENTE',
      `CREATED_AT`        DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      `UPDATED_AT`        DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`EVENTO_ID`),
      KEY `IDX_OUTBOX_POLL` (`ESTADO_GLOBAL`, `ORDEN_TOPOLOGICO`, `EVENTO_ID`),
      KEY `IDX_OUTBOX_TABLA_FECHA` (`TABLA`, `CREATED_AT`),
      CONSTRAINT `CHK_OUTBOX_OP` CHECK (`OPERACION` IN ('I','U','D')),
      CONSTRAINT `CHK_OUTBOX_PK_JSON` CHECK (JSON_VALID(`PK_JSON`))
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_estado_sucursal` (
      `EVENTO_ID`         BIGINT       NOT NULL,
      `SUC_CODIGO`        VARCHAR(32)  NOT NULL,
      `ESTADO`            ENUM('PENDIENTE','APLICADO','ERROR','OMITIDO','CUARENTENA','ERROR_FATAL')
                          NOT NULL DEFAULT 'PENDIENTE',
      `INTENTOS`          INT          NOT NULL DEFAULT 0,
      `NEXT_RETRY_AT`     DATETIME(3)  NULL DEFAULT NULL,
      `LOCKED_BY`         VARCHAR(64)  NULL DEFAULT NULL,
      `LOCKED_AT`         DATETIME(3)  NULL DEFAULT NULL,
      `LAST_ERROR_CODE`   INT          NULL DEFAULT NULL,
      `LAST_ERROR_MSG`    TEXT         NULL DEFAULT NULL,
      `APPLIED_AT`        DATETIME(3)  NULL DEFAULT NULL,
      `UPDATED_AT`        DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`EVENTO_ID`, `SUC_CODIGO`),
      KEY `IDX_EST_SUC_PEND` (`SUC_CODIGO`, `ESTADO`, `NEXT_RETRY_AT`, `EVENTO_ID`),
      CONSTRAINT `FK_EST_OUTBOX`
        FOREIGN KEY (`EVENTO_ID`) REFERENCES `adn_sync_outbox` (`EVENTO_ID`)
        ON DELETE CASCADE ON UPDATE CASCADE,
      CONSTRAINT `FK_EST_SUCURSAL`
        FOREIGN KEY (`SUC_CODIGO`) REFERENCES `adn_sucursales_sync` (`SUC_CODIGO`)
        ON DELETE RESTRICT ON UPDATE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_delete_audit` (
      `AUDIT_ID`          BIGINT       NOT NULL AUTO_INCREMENT,
      `EVENTO_ID`         BIGINT       NULL DEFAULT NULL,
      `TABLA`             VARCHAR(64)  NOT NULL,
      `PK_JSON`           LONGTEXT     NOT NULL,
      `OLD_ROW_JSON`      LONGTEXT     NULL DEFAULT NULL,
      `ORIGEN_USUARIO`    VARCHAR(128) NULL DEFAULT NULL,
      `ESTADO_REVISION`   ENUM('PENDIENTE','APROBADO_BAJA_LOGICA','DESCARTADO','RESUELTO_MANUAL')
                          NOT NULL DEFAULT 'PENDIENTE',
      `NOTAS_REVISION`    TEXT         NULL DEFAULT NULL,
      `REVISADO_POR`      VARCHAR(64)  NULL DEFAULT NULL,
      `REVISADO_AT`       DATETIME     NULL DEFAULT NULL,
      `CREATED_AT`        DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
      PRIMARY KEY (`AUDIT_ID`),
      KEY `IDX_DEL_AUDIT_ESTADO` (`ESTADO_REVISION`, `CREATED_AT`),
      KEY `IDX_DEL_AUDIT_TABLA` (`TABLA`, `CREATED_AT`)
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_config` (
      `CLAVE`             VARCHAR(64)  NOT NULL,
      `VALOR`             VARCHAR(255) NOT NULL,
      `DESCRIPCION`       VARCHAR(255) NULL DEFAULT NULL,
      `UPDATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      PRIMARY KEY (`CLAVE`)
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_drift_log` (
      `DRIFT_ID`          BIGINT       NOT NULL AUTO_INCREMENT,
      `SUC_CODIGO`        VARCHAR(32)  NOT NULL,
      `TABLA`             VARCHAR(64)  NOT NULL,
      `CONTEO_ORIGEN`     BIGINT       NOT NULL DEFAULT 0,
      `CONTEO_DESTINO`    BIGINT       NOT NULL DEFAULT 0,
      `DIFERENCIA`        BIGINT       NOT NULL DEFAULT 0,
      `FALTANTES_DESTINO` INT          NOT NULL DEFAULT 0,
      `EXTRA_DESTINO`     INT          NOT NULL DEFAULT 0,
      `DIFERENCIAS_HASH`  INT          NOT NULL DEFAULT 0,
      `DETALLE_JSON`      LONGTEXT     NULL DEFAULT NULL,
      `CHECKED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`DRIFT_ID`),
      KEY `IDX_DRIFT_SUC_TABLA` (`SUC_CODIGO`, `TABLA`, `CHECKED_AT`)
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_doccli_reglas` (
      `REGLA_ID`           INT          NOT NULL AUTO_INCREMENT,
      `SUC_CODIGO`         VARCHAR(32)  NOT NULL,
      `TIPODOC_ORIGEN`     VARCHAR(20)  NOT NULL,
      `TIPODOC_DESTINO`    VARCHAR(20)  NOT NULL,
      `TIPODOC_DEVOLUCION_PERMITIDOS` VARCHAR(120) NULL DEFAULT NULL,
      `MODO_NUMERO`        ENUM('COPIA_ORIGEN','CORRELATIVO_MASTER') NOT NULL DEFAULT 'COPIA_ORIGEN',
      `CAMPO_COMENTARIO`   VARCHAR(64)  NULL DEFAULT 'DCL_DESCRIDOWN',
      `FORMULA_COMENTARIO` TEXT         NULL,
      `ACTIVA`             TINYINT(1)   NOT NULL DEFAULT 1,
      `ULTIMO_SYNC_AT`     DATETIME     NULL DEFAULT NULL,
      `CREATED_AT`         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      `UPDATED_AT`         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      PRIMARY KEY (`REGLA_ID`),
      UNIQUE KEY `UK_SUC_TIPODOC` (`SUC_CODIGO`, `TIPODOC_ORIGEN`, `TIPODOC_DESTINO`),
      CONSTRAINT `FK_DOCCLI_REGLA_SUC`
        FOREIGN KEY (`SUC_CODIGO`) REFERENCES `adn_sucursales_sync` (`SUC_CODIGO`)
        ON DELETE CASCADE ON UPDATE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS `adn_sync_doccli_map` (
      `SUC_CODIGO`       VARCHAR(32) NOT NULL,
      `TIPODOC_ORIGEN`   VARCHAR(20) NOT NULL,
      `NUMERO_ORIGEN`    VARCHAR(40) NOT NULL,
      `TIPODOC_DESTINO`  VARCHAR(20) NOT NULL,
      `NUMERO_DESTINO`   VARCHAR(40) NOT NULL,
      `SYNCED_AT`        DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (`SUC_CODIGO`, `TIPODOC_ORIGEN`, `NUMERO_ORIGEN`, `TIPODOC_DESTINO`),
      KEY `IDX_DOCCLI_MAP_DEST` (`TIPODOC_DESTINO`, `NUMERO_DESTINO`)
    ) ENGINE=InnoDB DEFAULT CHARSET=latin1 COLLATE=latin1_swedish_ci
    """,
    """
    INSERT IGNORE INTO `adn_sync_config` (`CLAVE`, `VALOR`, `DESCRIPCION`) VALUES
      ('SYNC_ENABLED', '1', '1=worker procesa eventos, 0=pausa global'),
      ('PROPAGAR_UPDATE', '1', '1=propagar eventos U, 0=solo I y cuarentena D'),
      ('AUTO_HEAL_ENABLED', '1', '1=auditoría profunda auto-sana drift I/U desde ADN'),
      ('SINCRO_EXTERNAL_ENABLED', '0', '1=validar correlación CLT_VEN_CODIGO/adn_vendedores/adn_clirutas'),
      ('DOCCLI_AUTO_SYNC', '0', '1=sincronización periódica automática de Documentos/CXC'),
      ('DOCCLI_INTERVAL_SEC', '60', 'Intervalo en segundos para sync automático de Documentos/CXC'),
      ('DELETE_POLICY', 'QUARANTINE', 'Siempre QUARANTINE (sin borrado físico ciego)'),
      ('HEARTBEAT_WORKER', '', 'Último heartbeat del worker activo')
    """,
    """
    INSERT IGNORE INTO `adn_sucursales_sync`
      (`SUC_CODIGO`, `SCHEMA_DESTINO`, `DESCRIPCION`, `ACTIVO`, `MODO_PILOTO`, `PAUSADO_MANUAL`, `PRIORIDAD`)
    VALUES
      ('ADN001', 'adn001', 'Sucursal piloto 001', 1, 1, 0, 10),
      ('ADN002', 'adn002', 'Sucursal piloto 002', 1, 1, 0, 20),
      ('ADN003', 'adn003', 'Sucursal 003 (inactiva hasta validar piloto)', 0, 0, 1, 30)
    """,
]


def ensure_control_tables(settings: Settings) -> Tuple[bool, str, Dict[str, bool]]:
    """
    Crea (si no existen) las 6 tablas de control y semillas iniciales en el
    esquema maestro configurado (`settings.db_source_schema`).
    """
    status_map: Dict[str, bool] = {}
    conn = connect_mariadb(settings, schema=settings.db_source_schema, autocommit=False)
    try:
        with conn.cursor() as cur:
            cur.execute(f"USE {quote_ident(settings.db_source_schema)}")
            for stmt in DDL_STATEMENTS:
                cur.execute(stmt)
            # Migración segura: agregar TIPODOC_DEVOLUCION_PERMITIDOS si falta
            cur.execute(
                """
                SELECT COUNT(*) AS c
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s
                  AND TABLE_NAME = 'adn_sync_doccli_reglas'
                  AND COLUMN_NAME = 'TIPODOC_DEVOLUCION_PERMITIDOS'
                """,
                (settings.db_source_schema,),
            )
            if int(cur.fetchone()["c"]) == 0:
                cur.execute(
                    "ALTER TABLE `adn_sync_doccli_reglas` "
                    "ADD COLUMN `TIPODOC_DEVOLUCION_PERMITIDOS` VARCHAR(120) NULL DEFAULT NULL "
                    "AFTER `TIPODOC_DESTINO`"
                )
        conn.commit()

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT TABLE_NAME
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = %s
                """,
                (settings.db_source_schema,),
            )
            existing = {r["TABLE_NAME"].lower() for r in cur.fetchall()}

        for name in CONTROL_TABLE_NAMES:
            status_map[name] = name.lower() in existing

        ok_count = sum(1 for v in status_map.values() if v)
        ok = ok_count == len(CONTROL_TABLE_NAMES)
        msg = (
            f"Tablas de control verificadas en '{settings.db_source_schema}': "
            f"{ok_count}/{len(CONTROL_TABLE_NAMES)} listas."
        )
        return ok, msg, status_map
    except Exception as exc:
        conn.rollback()
        return False, f"Error creando tablas de control: {exc}", status_map
    finally:
        conn.close()
