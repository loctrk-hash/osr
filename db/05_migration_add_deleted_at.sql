-- Add soft-delete timestamp to pfShopControl
USE osr_DB;
SET SESSION time_zone = '+00:00';

-- Check if column exists before adding (MySQL 8.0+)
SET @col_exists = (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = 'osr_DB' AND table_name = 'pfShopControl' AND column_name = 'deletedAt'
);

SET @sql = IF(@col_exists = 0,
    'ALTER TABLE pfShopControl ADD COLUMN deletedAt DATETIME NULL DEFAULT NULL AFTER isActive, ADD INDEX idx_pfShopControl_deletedAt (deletedAt)',
    'SELECT "Column deletedAt already exists" AS msg'
);

PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;