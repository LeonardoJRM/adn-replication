-- ============================================================================
-- adn-replication - 01_control_tables.sql
-- Compatible con MariaDB 10.3.23 (latin1 / latin1_swedish_ci)
-- Ejecutar en el esquema maestro: adn
-- Todas las sentencias son idempotentes.
-- ============================================================================

USE `adn`;

-- ----------------------------------------------------------------------------
-- 1. Catálogo dinámico de sucursales destino
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `adn_sucursales_sync` (
  `SUC_CODIGO`        VARCHAR(32)  NOT NULL COMMENT 'Identificador lógico (ej. ADN001)',
  `SCHEMA_DESTINO`    VARCHAR(64)  NOT NULL COMMENT 'Nombre real de BD en MariaDB',
  `DESCRIPCION`       VARCHAR(120) NULL DEFAULT NULL,
  `ACTIVO`            TINYINT(1)   NOT NULL DEFAULT 1 COMMENT '1=recibe replicación',
  `MODO_PILOTO`       TINYINT(1)   NOT NULL DEFAULT 1 COMMENT '1=sucursal piloto/pruebas',
  `PAUSADO_MANUAL`    TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '1=pausado desde GUI/CLI',
  `PRIORIDAD`         INT          NOT NULL DEFAULT 100 COMMENT 'Menor número = mayor prioridad',
  `MAX_REINTENTOS`    INT          NOT NULL DEFAULT 10,
  `BLOQUEAR_UPDATE`   TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '1=no aplicar UPDATE en este destino',
  `ULTIMO_EVENTO_OK`  BIGINT       NULL DEFAULT NULL,
  `ULTIMO_SYNC_AT`    DATETIME     NULL DEFAULT NULL,
  `ULTIMO_ERROR`      TEXT         NULL DEFAULT NULL,
  `ULTIMO_ERROR_AT`   DATETIME     NULL DEFAULT NULL,
  `CREATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `UPDATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`SUC_CODIGO`),
  UNIQUE KEY `UK_SCHEMA_DESTINO` (`SCHEMA_DESTINO`),
  KEY `IDX_ACTIVO_PRIO` (`ACTIVO`, `PAUSADO_MANUAL`, `PRIORIDAD`)
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci
  COMMENT='Catálogo dinámico de bases operativas destino para replicación';

-- ----------------------------------------------------------------------------
-- 1b. Tablas configurables a replicar por sucursal (maestras + herencia FK)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `adn_sucursal_tablas_sync` (
  `SUC_CODIGO`        VARCHAR(32)  NOT NULL,
  `TABLA`             VARCHAR(64)  NOT NULL,
  `ACTIVA`            TINYINT(1)   NOT NULL DEFAULT 1,
  `ES_HERENCIA_FK`    TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '1=tabla padre agregada por herencia FK',
  `REQUERIDA_POR`     VARCHAR(255) NULL DEFAULT NULL,
  `INTERVALO_SEC`     INT          NOT NULL DEFAULT 5,
  `ORDEN_TOPOLOGICO`  SMALLINT     NOT NULL DEFAULT 100,
  `UPDATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`SUC_CODIGO`, `TABLA`),
  KEY `IDX_SUC_TABLA_ACT` (`SUC_CODIGO`, `ACTIVA`),
  CONSTRAINT `FK_SUC_TABLAS_SUC`
    FOREIGN KEY (`SUC_CODIGO`) REFERENCES `adn_sucursales_sync` (`SUC_CODIGO`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci
  COMMENT='Configuración dinámica de tablas y herencia FK a replicar por cada sucursal';

-- ----------------------------------------------------------------------------
-- 2. Cola Outbox de eventos (desacopla el COMMIT de ADN de las sucursales)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `adn_sync_outbox` (
  `EVENTO_ID`         BIGINT       NOT NULL AUTO_INCREMENT,
  `TABLA`             VARCHAR(64)  NOT NULL,
  `OPERACION`         CHAR(1)      NOT NULL COMMENT 'I=Insert, U=Update, D=Delete(cuarentena)',
  `PK_JSON`           LONGTEXT     NOT NULL COMMENT 'JSON con clave natural/primaria',
  `PAYLOAD_JSON`      LONGTEXT     NULL DEFAULT NULL COMMENT 'Snapshot opcional de referencia',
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
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci
  COMMENT='Cola persistente de eventos de replicación maestro -> sucursales';

-- ----------------------------------------------------------------------------
-- 3. Estado y reintentos independientes por sucursal (aislamiento de fallos)
-- ----------------------------------------------------------------------------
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
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci
  COMMENT='Estado por evento y sucursal para aislamiento y backoff independiente';

-- ----------------------------------------------------------------------------
-- 4. Auditoría / cuarentena de DELETE (nunca ejecuta borrado físico ciego)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `adn_sync_delete_audit` (
  `AUDIT_ID`          BIGINT       NOT NULL AUTO_INCREMENT,
  `EVENTO_ID`         BIGINT       NULL DEFAULT NULL,
  `TABLA`             VARCHAR(64)  NOT NULL,
  `PK_JSON`           LONGTEXT     NOT NULL,
  `OLD_ROW_JSON`      LONGTEXT     NULL DEFAULT NULL COMMENT 'Snapshot del registro antes de borrar en ADN',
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
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci
  COMMENT='Cuarentena de eventos DELETE en ADN para revisión humana/baja lógica';

-- ----------------------------------------------------------------------------
-- 5. Configuración dinámica global del motor (controlable desde GUI/CLI)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `adn_sync_config` (
  `CLAVE`             VARCHAR(64)  NOT NULL,
  `VALOR`             VARCHAR(255) NOT NULL,
  `DESCRIPCION`       VARCHAR(255) NULL DEFAULT NULL,
  `UPDATED_AT`        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`CLAVE`)
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci;

INSERT IGNORE INTO `adn_sync_config` (`CLAVE`, `VALOR`, `DESCRIPCION`) VALUES
  ('SYNC_ENABLED', '1', '1=worker procesa eventos, 0=pausa global'),
  ('PROPAGAR_UPDATE', '1', '1=propagar eventos U, 0=solo I y cuarentena D'),
  ('AUTO_HEAL_ENABLED', '1', '1=auditoría profunda auto-sana drift I/U desde ADN'),
  ('DELETE_POLICY', 'QUARANTINE', 'Siempre QUARANTINE (sin borrado físico ciego)'),
  ('HEARTBEAT_WORKER', '', 'Último heartbeat del worker activo');

-- ----------------------------------------------------------------------------
-- 6. Registro de auditoría de verificaciones de drift / reconciliación
-- ----------------------------------------------------------------------------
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
) ENGINE=InnoDB
  DEFAULT CHARSET=latin1
  COLLATE=latin1_swedish_ci;

-- ----------------------------------------------------------------------------
-- 7. Semilla inicial segura: solo piloto ADN001 / ADN002
--    (Ajustar SCHEMA_DESTINO si el nombre real difiere)
-- ----------------------------------------------------------------------------
INSERT IGNORE INTO `adn_sucursales_sync`
  (`SUC_CODIGO`, `SCHEMA_DESTINO`, `DESCRIPCION`, `ACTIVO`, `MODO_PILOTO`, `PAUSADO_MANUAL`, `PRIORIDAD`)
VALUES
  ('ADN001', 'adn001', 'Sucursal piloto 001', 1, 1, 0, 10),
  ('ADN002', 'adn002', 'Sucursal piloto 002', 1, 1, 0, 20),
  ('ADN003', 'adn003', 'Sucursal 003 (inactiva hasta validar piloto)', 0, 0, 1, 30);
