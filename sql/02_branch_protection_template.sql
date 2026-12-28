-- ============================================================================
-- adn-replication - 02_branch_protection_template.sql
-- Plantilla de protección para tablas maestras en sucursales (ADNxxx).
--
-- Objetivo:
--   1. Impedir ediciones manuales sobre catálogos maestros replicados.
--   2. Permitir escrituras únicamente cuando el worker establece:
--        SET @ADN_SYNC_BYPASS = 1;
--      (opcionalmente combinado con cuenta exclusiva adn_sync_user).
--
-- Reemplazar {{BRANCH_SCHEMA}} por ej. adn001, adn002, etc.
-- Recomendación: probar primero en adn001 antes de desplegar masivamente.
-- ============================================================================

USE `{{BRANCH_SCHEMA}}`;

DELIMITER $$

-- Ejemplo para adn_productos (repetir/generar con scripts/generate_branch_guards.py)
DROP TRIGGER IF EXISTS `trg_guard_bi_adn_productos`$$
CREATE TRIGGER `trg_guard_bi_adn_productos`
BEFORE INSERT ON `adn_productos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Tabla maestra protegida: los cambios en adn_productos deben hacerse en ADN.';
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_guard_bu_adn_productos`$$
CREATE TRIGGER `trg_guard_bu_adn_productos`
BEFORE UPDATE ON `adn_productos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Tabla maestra protegida: actualice adn_productos únicamente en ADN.';
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_guard_bd_adn_productos`$$
CREATE TRIGGER `trg_guard_bd_adn_productos`
BEFORE DELETE ON `adn_productos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Tabla maestra protegida: no se permite DELETE directo en sucursal.';
  END IF;
END$$

DELIMITER ;

-- ============================================================================
-- Opción complementaria recomendada: permisos de usuario de aplicación
-- (En lugar de GRANT ALL ON adn001.*, otorgar solo SELECT sobre las 12 tablas
--  maestras al usuario operativo de caja/ERP en la sucursal.)
-- ============================================================================
