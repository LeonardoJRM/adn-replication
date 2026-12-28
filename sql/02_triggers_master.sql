-- ============================================================================
-- adn-replication - Triggers generados automáticamente (MariaDB 10.3.23)
-- Esquema origen: adn
-- AFTER INSERT: SI | AFTER UPDATE: SI | AFTER DELETE (cuarentena): SI
-- Script idempotente (DROP TRIGGER IF EXISTS).
-- Los triggers NO bloquean el maestro con conexiones a sucursales: solo
-- encolan un evento liviano en adn_sync_outbox.
-- ============================================================================

USE `adn`;

DELIMITER $$

-- ----------------------------------------------------------------------------
-- Tabla: adn_marcas (orden=10, PK=['MAR_CODIGO'])
-- Nota: Catálogo base de marcas
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_marcas`$$
CREATE TRIGGER `trg_sync_ai_adn_marcas`
AFTER INSERT ON `adn_marcas`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_marcas', 'I', JSON_OBJECT('MAR_CODIGO', NEW.`MAR_CODIGO`), 10, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_marcas`$$
CREATE TRIGGER `trg_sync_au_adn_marcas`
AFTER UPDATE ON `adn_marcas`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_marcas', 'U', JSON_OBJECT('MAR_CODIGO', NEW.`MAR_CODIGO`), 10, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_marcas`$$
CREATE TRIGGER `trg_sync_ad_adn_marcas`
AFTER DELETE ON `adn_marcas`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_marcas', 'D', JSON_OBJECT('MAR_CODIGO', OLD.`MAR_CODIGO`), 10, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_marcas', JSON_OBJECT('MAR_CODIGO', OLD.`MAR_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_departamentos (orden=20, PK=['DEP_CODIGO'])
-- Nota: Catálogo base de departamentos
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_departamentos`$$
CREATE TRIGGER `trg_sync_ai_adn_departamentos`
AFTER INSERT ON `adn_departamentos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_departamentos', 'I', JSON_OBJECT('DEP_CODIGO', NEW.`DEP_CODIGO`), 20, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_departamentos`$$
CREATE TRIGGER `trg_sync_au_adn_departamentos`
AFTER UPDATE ON `adn_departamentos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_departamentos', 'U', JSON_OBJECT('DEP_CODIGO', NEW.`DEP_CODIGO`), 20, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_departamentos`$$
CREATE TRIGGER `trg_sync_ad_adn_departamentos`
AFTER DELETE ON `adn_departamentos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_departamentos', 'D', JSON_OBJECT('DEP_CODIGO', OLD.`DEP_CODIGO`), 20, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_departamentos', JSON_OBJECT('DEP_CODIGO', OLD.`DEP_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_categorias (orden=30, PK=['CAT_CODIGO'])
-- Nota: Catálogo base de categorías
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_categorias`$$
CREATE TRIGGER `trg_sync_ai_adn_categorias`
AFTER INSERT ON `adn_categorias`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_categorias', 'I', JSON_OBJECT('CAT_CODIGO', NEW.`CAT_CODIGO`), 30, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_categorias`$$
CREATE TRIGGER `trg_sync_au_adn_categorias`
AFTER UPDATE ON `adn_categorias`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_categorias', 'U', JSON_OBJECT('CAT_CODIGO', NEW.`CAT_CODIGO`), 30, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_categorias`$$
CREATE TRIGGER `trg_sync_ad_adn_categorias`
AFTER DELETE ON `adn_categorias`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_categorias', 'D', JSON_OBJECT('CAT_CODIGO', OLD.`CAT_CODIGO`), 30, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_categorias', JSON_OBJECT('CAT_CODIGO', OLD.`CAT_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_grupos (orden=40, PK=['GPO_CODIGO'])
-- Nota: Catálogo de grupos (FKs externas a adn_cuentas)
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_grupos`$$
CREATE TRIGGER `trg_sync_ai_adn_grupos`
AFTER INSERT ON `adn_grupos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_grupos', 'I', JSON_OBJECT('GPO_CODIGO', NEW.`GPO_CODIGO`), 40, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_grupos`$$
CREATE TRIGGER `trg_sync_au_adn_grupos`
AFTER UPDATE ON `adn_grupos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_grupos', 'U', JSON_OBJECT('GPO_CODIGO', NEW.`GPO_CODIGO`), 40, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_grupos`$$
CREATE TRIGGER `trg_sync_ad_adn_grupos`
AFTER DELETE ON `adn_grupos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_grupos', 'D', JSON_OBJECT('GPO_CODIGO', OLD.`GPO_CODIGO`), 40, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_grupos', JSON_OBJECT('GPO_CODIGO', OLD.`GPO_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_clientes (orden=50, PK=['CLT_CODIGO'])
-- Nota: Entidad clientes (FKs externas a tablas auxiliares de cliente/geo)
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_clientes`$$
CREATE TRIGGER `trg_sync_ai_adn_clientes`
AFTER INSERT ON `adn_clientes`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_clientes', 'I', JSON_OBJECT('CLT_CODIGO', NEW.`CLT_CODIGO`), 50, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_clientes`$$
CREATE TRIGGER `trg_sync_au_adn_clientes`
AFTER UPDATE ON `adn_clientes`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_clientes', 'U', JSON_OBJECT('CLT_CODIGO', NEW.`CLT_CODIGO`), 50, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_clientes`$$
CREATE TRIGGER `trg_sync_ad_adn_clientes`
AFTER DELETE ON `adn_clientes`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_clientes', 'D', JSON_OBJECT('CLT_CODIGO', OLD.`CLT_CODIGO`), 50, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_clientes', JSON_OBJECT('CLT_CODIGO', OLD.`CLT_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_proveedores (orden=60, PK=['PVD_CODIGO'])
-- Nota: Entidad proveedores (FKs externas a adn_cuentas/contribuyente)
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_proveedores`$$
CREATE TRIGGER `trg_sync_ai_adn_proveedores`
AFTER INSERT ON `adn_proveedores`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_proveedores', 'I', JSON_OBJECT('PVD_CODIGO', NEW.`PVD_CODIGO`), 60, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_proveedores`$$
CREATE TRIGGER `trg_sync_au_adn_proveedores`
AFTER UPDATE ON `adn_proveedores`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_proveedores', 'U', JSON_OBJECT('PVD_CODIGO', NEW.`PVD_CODIGO`), 60, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_proveedores`$$
CREATE TRIGGER `trg_sync_ad_adn_proveedores`
AFTER DELETE ON `adn_proveedores`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_proveedores', 'D', JSON_OBJECT('PVD_CODIGO', OLD.`PVD_CODIGO`), 60, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_proveedores', JSON_OBJECT('PVD_CODIGO', OLD.`PVD_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_productos (orden=70, PK=['PDT_CODIGO'])
-- Nota: PDT_ID es AUTO_INCREMENT UNIQUE: se excluye en destino para evitar colisiones
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_productos`$$
CREATE TRIGGER `trg_sync_ai_adn_productos`
AFTER INSERT ON `adn_productos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_productos', 'I', JSON_OBJECT('PDT_CODIGO', NEW.`PDT_CODIGO`), 70, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_productos`$$
CREATE TRIGGER `trg_sync_au_adn_productos`
AFTER UPDATE ON `adn_productos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_productos', 'U', JSON_OBJECT('PDT_CODIGO', NEW.`PDT_CODIGO`), 70, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_productos`$$
CREATE TRIGGER `trg_sync_ad_adn_productos`
AFTER DELETE ON `adn_productos`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_productos', 'D', JSON_OBJECT('PDT_CODIGO', OLD.`PDT_CODIGO`), 70, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_productos', JSON_OBJECT('PDT_CODIGO', OLD.`PDT_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_undagru (orden=80, PK=['UGR_PDT_CODIGO', 'UGR_UND_ID'])
-- Nota: Movido después de adn_productos por FK real UGR_PDT_CODIGO -> PDT_CODIGO
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_undagru`$$
CREATE TRIGGER `trg_sync_ai_adn_undagru`
AFTER INSERT ON `adn_undagru`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undagru', 'I', JSON_OBJECT('UGR_PDT_CODIGO', NEW.`UGR_PDT_CODIGO`, 'UGR_UND_ID', NEW.`UGR_UND_ID`), 80, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_undagru`$$
CREATE TRIGGER `trg_sync_au_adn_undagru`
AFTER UPDATE ON `adn_undagru`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undagru', 'U', JSON_OBJECT('UGR_PDT_CODIGO', NEW.`UGR_PDT_CODIGO`, 'UGR_UND_ID', NEW.`UGR_UND_ID`), 80, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_undagru`$$
CREATE TRIGGER `trg_sync_ad_adn_undagru`
AFTER DELETE ON `adn_undagru`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undagru', 'D', JSON_OBJECT('UGR_PDT_CODIGO', OLD.`UGR_PDT_CODIGO`, 'UGR_UND_ID', OLD.`UGR_UND_ID`), 80, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_undagru', JSON_OBJECT('UGR_PDT_CODIGO', OLD.`UGR_PDT_CODIGO`, 'UGR_UND_ID', OLD.`UGR_UND_ID`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_undprod (orden=90, PK=['UPP_PDT_CODIGO'])
-- Nota: Extensión de unidad principal por producto
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_undprod`$$
CREATE TRIGGER `trg_sync_ai_adn_undprod`
AFTER INSERT ON `adn_undprod`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undprod', 'I', JSON_OBJECT('UPP_PDT_CODIGO', NEW.`UPP_PDT_CODIGO`), 90, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_undprod`$$
CREATE TRIGGER `trg_sync_au_adn_undprod`
AFTER UPDATE ON `adn_undprod`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undprod', 'U', JSON_OBJECT('UPP_PDT_CODIGO', NEW.`UPP_PDT_CODIGO`), 90, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_undprod`$$
CREATE TRIGGER `trg_sync_ad_adn_undprod`
AFTER DELETE ON `adn_undprod`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undprod', 'D', JSON_OBJECT('UPP_PDT_CODIGO', OLD.`UPP_PDT_CODIGO`), 90, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_undprod', JSON_OBJECT('UPP_PDT_CODIGO', OLD.`UPP_PDT_CODIGO`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_undmulti (orden=100, PK=['mul_ugr_pdt_codigo', 'mul_ugr_und_id', 'mul_multiplo'])
-- Nota: Respeta mayúsculas/minúsculas reales de columnas mul_*
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_undmulti`$$
CREATE TRIGGER `trg_sync_ai_adn_undmulti`
AFTER INSERT ON `adn_undmulti`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undmulti', 'I', JSON_OBJECT('mul_ugr_pdt_codigo', NEW.`mul_ugr_pdt_codigo`, 'mul_ugr_und_id', NEW.`mul_ugr_und_id`, 'mul_multiplo', NEW.`mul_multiplo`), 100, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_undmulti`$$
CREATE TRIGGER `trg_sync_au_adn_undmulti`
AFTER UPDATE ON `adn_undmulti`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undmulti', 'U', JSON_OBJECT('mul_ugr_pdt_codigo', NEW.`mul_ugr_pdt_codigo`, 'mul_ugr_und_id', NEW.`mul_ugr_und_id`, 'mul_multiplo', NEW.`mul_multiplo`), 100, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_undmulti`$$
CREATE TRIGGER `trg_sync_ad_adn_undmulti`
AFTER DELETE ON `adn_undmulti`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_undmulti', 'D', JSON_OBJECT('mul_ugr_pdt_codigo', OLD.`mul_ugr_pdt_codigo`, 'mul_ugr_und_id', OLD.`mul_ugr_und_id`, 'mul_multiplo', OLD.`mul_multiplo`), 100, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_undmulti', JSON_OBJECT('mul_ugr_pdt_codigo', OLD.`mul_ugr_pdt_codigo`, 'mul_ugr_und_id', OLD.`mul_ugr_und_id`, 'mul_multiplo', OLD.`mul_multiplo`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_barras (orden=110, PK=['BAR_BARRA'])
-- Nota: Clave única real BAR_BARRA (no tiene PRIMARY KEY declarada)
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_barras`$$
CREATE TRIGGER `trg_sync_ai_adn_barras`
AFTER INSERT ON `adn_barras`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_barras', 'I', JSON_OBJECT('BAR_BARRA', NEW.`BAR_BARRA`), 110, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_barras`$$
CREATE TRIGGER `trg_sync_au_adn_barras`
AFTER UPDATE ON `adn_barras`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_barras', 'U', JSON_OBJECT('BAR_BARRA', NEW.`BAR_BARRA`), 110, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_barras`$$
CREATE TRIGGER `trg_sync_ad_adn_barras`
AFTER DELETE ON `adn_barras`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_barras', 'D', JSON_OBJECT('BAR_BARRA', OLD.`BAR_BARRA`), 110, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_barras', JSON_OBJECT('BAR_BARRA', OLD.`BAR_BARRA`), USER(), 'PENDIENTE');
  END IF;
END$$

-- ----------------------------------------------------------------------------
-- Tabla: adn_ubicaprod (orden=120, PK=['UBI_ID'])
-- Nota: ADVERTENCIA: la única PK actual es UBI_ID (AUTO_INCREMENT). Mientras no se defina clave natural compuesta (ej. UBI_PDT_CODIGO + ubicación), el worker advierte y requiere confirmación o mapeo explícito.
-- [ATENCIÓN] Tabla sin clave natural única confirmada: revise PK_MAP antes de producción.
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS `trg_sync_ai_adn_ubicaprod`$$
CREATE TRIGGER `trg_sync_ai_adn_ubicaprod`
AFTER INSERT ON `adn_ubicaprod`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_ubicaprod', 'I', JSON_OBJECT('UBI_ID', NEW.`UBI_ID`), 120, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_au_adn_ubicaprod`$$
CREATE TRIGGER `trg_sync_au_adn_ubicaprod`
AFTER UPDATE ON `adn_ubicaprod`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_ubicaprod', 'U', JSON_OBJECT('UBI_ID', NEW.`UBI_ID`), 120, USER(), 'PENDIENTE');
  END IF;
END$$

DROP TRIGGER IF EXISTS `trg_sync_ad_adn_ubicaprod`$$
CREATE TRIGGER `trg_sync_ad_adn_ubicaprod`
AFTER DELETE ON `adn_ubicaprod`
FOR EACH ROW
BEGIN
  IF COALESCE(@ADN_SYNC_BYPASS, 0) <> 1 THEN
    INSERT INTO `adn_sync_outbox`
      (`TABLA`, `OPERACION`, `PK_JSON`, `ORDEN_TOPOLOGICO`, `ORIGEN_USUARIO`, `ESTADO_GLOBAL`)
    VALUES
      ('adn_ubicaprod', 'D', JSON_OBJECT('UBI_ID', OLD.`UBI_ID`), 120, USER(), 'CUARENTENA');

    INSERT INTO `adn_sync_delete_audit`
      (`EVENTO_ID`, `TABLA`, `PK_JSON`, `ORIGEN_USUARIO`, `ESTADO_REVISION`)
    VALUES
      (LAST_INSERT_ID(), 'adn_ubicaprod', JSON_OBJECT('UBI_ID', OLD.`UBI_ID`), USER(), 'PENDIENTE');
  END IF;
END$$

DELIMITER ;
