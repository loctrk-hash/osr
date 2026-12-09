-- Seed the shop role catalogue. Safe to re-run.
-- roleId is a stable ASCII code; do not change it after data exists.

USE osr_DB;
SET SESSION time_zone = '+00:00';

INSERT INTO pfShopRole (roleId, roleName, description, isActive)
VALUES
  ('guest',   '訪客',   '尚未加入店家的訪客（僅可使用受限功能）', 1),
  ('manager', '店長',   '店家最高權限，管理所屬店家所有帳號', 1),
  ('FOH',     '外場人員', 'front-of-house，含帶位、點餐與櫃檯收銀', 1),
  ('cashier', '收銀員', '櫃檯收銀', 1),
  ('host',    '帶位員', '帶位', 1)
AS incoming
ON DUPLICATE KEY UPDATE
  roleName    = incoming.roleName,
  description = incoming.description,
  isActive    = incoming.isActive;
