-- Audit log table for platform management operations
-- Phase: Audit Trail

USE osr_DB;
SET SESSION time_zone = '+00:00';

CREATE TABLE IF NOT EXISTS pfAuditLog (
  id             BIGINT NOT NULL AUTO_INCREMENT,
  -- Actor (operator)
  actorUserId    VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  actorUserName  VARCHAR(128) NOT NULL,
  actorUserLevel TINYINT NOT NULL,
  actorIp        VARCHAR(64) NULL,
  actorUserAgent VARCHAR(512) NULL,
  -- Target
  targetType     ENUM('platform_account', 'shop', 'shop_manager', 'role_auth') NOT NULL,
  targetId       VARCHAR(64) NOT NULL,
  targetName     VARCHAR(128) NULL,
  -- Action
  action         ENUM(
    'create', 'update', 'delete', 'deactivate', 'activate',
    'password_reset', 'password_change', 'login', 'logout',
    'assign_manager', 'remove_manager', 'change_manager',
    'set_role_auth'
  ) NOT NULL,
  -- Change details
  oldValues      JSON NULL,
  newValues      JSON NULL,
  -- Request correlation
  requestId      VARCHAR(64) NULL,
  -- Timestamp
  createdAt      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  -- Indexes
  PRIMARY KEY (id),
  KEY idx_audit_actor (actorUserId, createdAt),
  KEY idx_audit_target (targetType, targetId, createdAt),
  KEY idx_audit_action (action, createdAt),
  KEY idx_audit_created (createdAt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;