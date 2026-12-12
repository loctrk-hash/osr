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

-- Seed pfRoleAuth: which role may execute which program.
-- programName uses ASCII snake_case codes.

INSERT INTO pfRoleAuth (roleId, programName, isExecute) VALUES
  -- manager: all programs
  ('manager', 'shop_manage',        1),
  ('manager', 'view_biz',           1),
  ('manager', 'create_product',     1),
  ('manager', 'create_invite',      1),
  ('manager', 'calc_order',         1),
  ('manager', 'checkout_order',     1),
  ('manager', 'photo_order',        1),
  ('manager', 'edit_order',         1),
  -- FOH: calc, checkout, photo, edit
  ('FOH',     'calc_order',         1),
  ('FOH',     'checkout_order',     1),
  ('FOH',     'photo_order',        1),
  ('FOH',     'edit_order',         1),
  -- cashier: calc, checkout only
  ('cashier', 'calc_order',         1),
  ('cashier', 'checkout_order',     1),
  -- host: photo, edit only
  ('host',    'photo_order',        1),
  ('host',    'edit_order',         1)
AS incoming
ON DUPLICATE KEY UPDATE
  isExecute = incoming.isExecute;
