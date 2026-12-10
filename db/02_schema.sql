-- OSR multi-shop schema.
-- Apply as a MySQL administrator after 00_create_database.sql.
--
-- All DATETIME values are stored as UTC. Set the session time zone before
-- inserting or updating rows; the application must do the same on connect.
-- This SET only affects the current connection, not MySQL's global setting.

USE osr_DB;
SET SESSION time_zone = '+00:00';

-- ---------------------------------------------------------------------------
-- Platform-managed tables
-- ---------------------------------------------------------------------------

-- Shop role catalogue. roleId is a stable ASCII code; roleName is display text.
CREATE TABLE IF NOT EXISTS pfShopRole (
  id          INT NOT NULL AUTO_INCREMENT,
  roleId      VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  roleName    VARCHAR(64) NOT NULL,
  description VARCHAR(255) NULL DEFAULT NULL,
  isActive    TINYINT(1) NOT NULL DEFAULT 1,
  createdAt   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_pfShopRole_roleId (roleId)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Platform managers. A manager can log in with userId/password and/or LINE.
CREATE TABLE IF NOT EXISTS pfUserInfo (
  id           INT NOT NULL AUTO_INCREMENT,
  userId       VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  userName     VARCHAR(128) NOT NULL,
  userPasswd   VARCHAR(255) NOT NULL,
  lineId       VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  lineDispName VARCHAR(128) NULL DEFAULT NULL,
  userLevel    TINYINT NOT NULL DEFAULT 25,
  lastLoginAt  DATETIME NULL DEFAULT NULL,
  isActive     TINYINT(1) NOT NULL DEFAULT 1,
  createdAt    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_pfUserInfo_userId (userId),
  UNIQUE KEY uk_pfUserInfo_lineId (lineId)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Shop control/ownership data. Managed by the platform.
CREATE TABLE IF NOT EXISTS pfShopControl (
  id        INT NOT NULL AUTO_INCREMENT,
  shopId    VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  shopName  VARCHAR(128) NULL DEFAULT NULL,
  bossName  VARCHAR(128) NULL DEFAULT NULL,
  bossTel   VARCHAR(32) NULL DEFAULT NULL,
  contact1  VARCHAR(128) NOT NULL,
  contact2  VARCHAR(128) NULL DEFAULT NULL,
  isActive  TINYINT(1) NOT NULL DEFAULT 1,
  createdAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_pfShopControl_shopId (shopId),
  KEY idx_pfShopControl_contact1 (contact1),
  KEY idx_pfShopControl_bossTel (bossTel)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Which role may execute which program.
CREATE TABLE IF NOT EXISTS pfRoleAuth (
  id          INT NOT NULL AUTO_INCREMENT,
  roleId      VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  programName VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  isExecute   TINYINT(1) NOT NULL DEFAULT 0,
  createdAt   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_pfRoleAuth_role_program (roleId, programName),
  KEY idx_pfRoleAuth_programName (programName),
  CONSTRAINT fk_pfRoleAuth_role
    FOREIGN KEY (roleId) REFERENCES pfShopRole (roleId)
    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- Shared shop tables
-- ---------------------------------------------------------------------------

-- Editable shop profile. One row per shop (1:1 with pfShopControl).
CREATE TABLE IF NOT EXISTS shopInfo (
  id        INT NOT NULL AUTO_INCREMENT,
  shopId    VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  shopName  VARCHAR(128) NOT NULL,
  tel       VARCHAR(32) NULL DEFAULT NULL,
  addr      VARCHAR(255) NULL DEFAULT NULL,
  isActive  TINYINT(1) NOT NULL DEFAULT 1,
  createdAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_shopInfo_shopId (shopId),
  CONSTRAINT fk_shopInfo_shop
    FOREIGN KEY (shopId) REFERENCES pfShopControl (shopId)
    ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Shop staff. lineId is the durable identity; defaultShop/defaultRole are a
-- convenience pointer and must be validated together by the application.
CREATE TABLE IF NOT EXISTS shopUserInfo (
  id           INT NOT NULL AUTO_INCREMENT,
  lineId       VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  lineDispName VARCHAR(128) NULL DEFAULT NULL,
  nickName     VARCHAR(64) NULL DEFAULT NULL,
  phone        VARCHAR(32) NULL DEFAULT NULL,
  email        VARCHAR(128) NULL DEFAULT NULL,
  defaultShop  VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  defaultRole  VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  lastLoginAt  DATETIME NULL DEFAULT NULL,
  isActive     TINYINT(1) NOT NULL DEFAULT 1,
  createdAt    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_shopUserInfo_lineId (lineId),
  KEY idx_shopUserInfo_defaultShop (defaultShop),
  KEY idx_shopUserInfo_defaultRole (defaultRole),
  CONSTRAINT fk_shopUserInfo_defaultShop
    FOREIGN KEY (defaultShop) REFERENCES pfShopControl (shopId)
    ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_shopUserInfo_defaultRole
    FOREIGN KEY (defaultRole) REFERENCES pfShopRole (roleId)
    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Guest invitations used to join a shop (Phase 3).
-- State machine: awaiting_guest -> submitted -> approved | rejected.
-- requestedRoleId is chosen by the owner when creating the code; roleId is the
-- final role chosen at approval time (may differ from requestedRoleId).
CREATE TABLE IF NOT EXISTS shopGuestInvite (
  id               INT NOT NULL AUTO_INCREMENT,
  shopId           VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  inviterLineId    VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  inviteCode       VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  expiredAt        DATETIME NOT NULL,
  guestLineId      VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  guestNickName    VARCHAR(64) NULL DEFAULT NULL,
  guestDescription VARCHAR(255) NULL DEFAULT NULL,
  state            VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'awaiting_guest',
  requestedRoleId  VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  roleId           VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  submittedAt      DATETIME NULL DEFAULT NULL,
  reviewedAt       DATETIME NULL DEFAULT NULL,
  reviewedByLineId VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL,
  reviewNote       VARCHAR(255) NULL DEFAULT NULL,
  createdAt        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_shopGuestInvite_inviteCode (inviteCode),
  KEY idx_shopGuestInvite_shop_state (shopId, state),
  KEY idx_shopGuestInvite_inviter_state (inviterLineId, state),
  KEY idx_shopGuestInvite_guest (guestLineId),
  CONSTRAINT fk_shopGuestInvite_shop
    FOREIGN KEY (shopId) REFERENCES pfShopControl (shopId)
    ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_shopGuestInvite_requestedRole
    FOREIGN KEY (requestedRoleId) REFERENCES pfShopRole (roleId)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  CONSTRAINT fk_shopGuestInvite_role
    FOREIGN KEY (roleId) REFERENCES pfShopRole (roleId)
    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- A staff member may work at more than one shop. One role per shop.
CREATE TABLE IF NOT EXISTS userShop (
  id         INT NOT NULL AUTO_INCREMENT,
  shopUserId INT NOT NULL,
  shopId     VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  roleId     VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  isActive   TINYINT(1) NOT NULL DEFAULT 1,
  createdAt  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updatedAt  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_userShop_user_shop (shopUserId, shopId),
  KEY idx_userShop_shopId (shopId),
  KEY idx_userShop_roleId (roleId),
  CONSTRAINT fk_userShop_user
    FOREIGN KEY (shopUserId) REFERENCES shopUserInfo (id)
    ON UPDATE CASCADE ON DELETE CASCADE,
  CONSTRAINT fk_userShop_shop
    FOREIGN KEY (shopId) REFERENCES pfShopControl (shopId)
    ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_userShop_role
    FOREIGN KEY (roleId) REFERENCES pfShopRole (roleId)
    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
