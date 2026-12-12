-- Archive tables for audit log retention (2-7 years)
-- Phase: Audit Trail - Retention Strategy
-- 歸檔表結構與 pfAuditLog 完全相同，不壓縮，保持可查詢
-- 命名規則：pfAuditLog_archive_YYYYMM (如 pfAuditLog_archive_202401)
-- 由月度排程腳本 audit_rotation.sh 自動建立/刪除

USE osr_DB;
SET SESSION time_zone = '+00:00';

-- 歸檔表模板（由腳本按月動態建立，結構參考此定義）
-- CREATE TABLE IF NOT EXISTS pfAuditLog_archive_YYYYMM LIKE pfAuditLog;

-- 本檔案僅作結構參考，實際分表由 audit_rotation.sh 每月動態 CREATE TABLE ... LIKE pfAuditLog
-- 以下為手動建立範例（部署時可預先建立近期幾個月份）：

-- CREATE TABLE IF NOT EXISTS pfAuditLog_archive_202401 LIKE pfAuditLog;
-- CREATE TABLE IF NOT EXISTS pfAuditLog_archive_202402 LIKE pfAuditLog;
-- CREATE TABLE IF NOT EXISTS pfAuditLog_archive_202403 LIKE pfAuditLog;

-- 注意：
-- 1. 歸檔表不需要 AUTO_INCREMENT（id 來自主表），但保留 PRIMARY KEY 以維持結構一致
-- 2. 索引與主表相同，支援同樣查詢模式
-- 3. 7 年後由 audit_rotation.sh 直接 DROP TABLE 刪除，無需 OPTIMIZE TABLE
-- 4. 如需查詢跨月歸檔資料，應用層可 UNION ALL 多張歸檔表，或建立合併視圖