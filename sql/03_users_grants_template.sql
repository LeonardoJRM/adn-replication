-- ============================================================================
-- adn-replication - 03_users_grants_template.sql
-- Usuario dedicado con mínimos privilegios para el worker adn-replication.
-- Reemplazar CHANGE_ME_STRONG_PASSWORD antes de ejecutar.
-- ============================================================================

CREATE USER IF NOT EXISTS 'adn_sync_user'@'127.0.0.1'
  IDENTIFIED BY 'CHANGE_ME_STRONG_PASSWORD';

CREATE USER IF NOT EXISTS 'adn_sync_user'@'localhost'
  IDENTIFIED BY 'CHANGE_ME_STRONG_PASSWORD';

-- Lectura de metadatos de esquema
GRANT SELECT ON `information_schema`.* TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT ON `information_schema`.* TO 'adn_sync_user'@'localhost';

-- En el maestro (adn): lectura de las 12 tablas y gestión de tablas de control
GRANT SELECT ON `adn`.* TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE, DELETE ON `adn`.`adn_sucursales_sync` TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE, DELETE ON `adn`.`adn_sync_outbox` TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE, DELETE ON `adn`.`adn_sync_estado_sucursal` TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON `adn`.`adn_sync_delete_audit` TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON `adn`.`adn_sync_config` TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT ON `adn`.`adn_sync_drift_log` TO 'adn_sync_user'@'127.0.0.1';

GRANT SELECT ON `adn`.* TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON `adn`.`adn_sucursales_sync` TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON `adn`.`adn_sync_outbox` TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON `adn`.`adn_sync_estado_sucursal` TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `adn`.`adn_sync_delete_audit` TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `adn`.`adn_sync_config` TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT ON `adn`.`adn_sync_drift_log` TO 'adn_sync_user'@'localhost';

-- En sucursales piloto (repetir al agregar cada nueva sucursal)
GRANT SELECT, INSERT, UPDATE ON `adn001`.* TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON `adn002`.* TO 'adn_sync_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE ON `adn001`.* TO 'adn_sync_user'@'localhost';
GRANT SELECT, INSERT, UPDATE ON `adn002`.* TO 'adn_sync_user'@'localhost';

-- IMPORTANTE: NO se otorga DELETE sobre tablas maestras de sucursales.
-- Los DELETE del maestro siempre se envían a cuarentena (adn_sync_delete_audit).

FLUSH PRIVILEGES;
