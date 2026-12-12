-- Seed default platform manager: platManager / platManager
-- Password is Argon2id hashed. Re-run safe.

USE osr_DB;
SET SESSION time_zone = '+00:00';

-- Argon2id hash of "platManager" (generated at init_db.sh runtime, here placeholder)
-- Actual hash will be substituted by init_db.sh using argon2-cffi
INSERT INTO pfUserInfo (userId, userName, userPasswd, userLevel, isActive)
VALUES ('platManager', 'Platform Manager', '__PLAT_MANAGER_HASH__', 100, 1)
AS incoming
ON DUPLICATE KEY UPDATE
  userName     = incoming.userName,
  userPasswd   = incoming.userPasswd,
  userLevel    = incoming.userLevel,
  isActive     = incoming.isActive;