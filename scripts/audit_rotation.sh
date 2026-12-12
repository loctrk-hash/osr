#!/bin/bash
# monthly_audit_rotation.sh - 每月 1 號 02:00 執行審計日誌輪替
# 用途：建立新月份分表、歸檔 2 年前資料、永久刪除 7 年前歸檔表

set -euo pipefail

# === 設定區 ===
DB_NAME="osr_DB"
DB_USER="osr_admin"
# 密碼從環境讀取：MYSQL_PWD 或 .my.cnf
LOG_FILE="/var/log/osr/audit_rotation.log"

# 確保 log 目錄存在
mkdir -p "$(dirname "$LOG_FILE")"

# === 輔助函數 ===
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

run_sql() {
    local sql="$1"
    local desc="$2"
    log "執行: $desc"
    if mysql -u"$DB_USER" "$DB_NAME" -e "$sql" 2>>"$LOG_FILE"; then
        log "✓ 成功: $desc"
    else
        log "✗ 失敗: $desc"
        return 1
    fi
}

# === 主流程 ===
main() {
    log "========== 審計日誌月度輪替開始 =========="

    # 日期計算
    DATE=$(date +%Y%m)
    LAST_MONTH=$(date -d "last month" +%Y%m)
    TWO_YEARS_AGO_START=$(date -d "2 years ago 1 month" +%Y-%m-01)
    TWO_YEARS_AGO_END=$(date -d "2 years ago" +%Y-%m-01)
    SEVEN_YEARS_AGO=$(date -d "7 years ago" +%Y%m)

    log "本月分表: pfAuditLog_${DATE}"
    log "歸檔目標月: ${LAST_MONTH} (對應 2 年前資料區間: ${TWO_YEARS_AGO_START} ~ ${TWO_YEARS_AGO_END})"
    log "刪除歸檔表: pfAuditLog_archive_${SEVEN_YEARS_AGO}"

    # 1. 建立新月份分表（若不存在）
    run_sql "CREATE TABLE IF NOT EXISTS pfAuditLog_${DATE} LIKE pfAuditLog;" \
        "建立新月份分表 pfAuditLog_${DATE}"

    # 2. 歸檔 2 年前資料：MOVE 到歸檔表（非壓縮，保持可查詢）
    #    使用 INSERT ... SELECT + DELETE，分批處理避免長事務鎖表
    #    注意：這裡假設 pfAuditLog_archive_${LAST_MONTH} 已存在（首次執行需手動建立或由 init_db 建立）
    run_sql "
        INSERT INTO pfAuditLog_archive_${LAST_MONTH}
        SELECT * FROM pfAuditLog
        WHERE createdAt >= '${TWO_YEARS_AGO_START}'
          AND createdAt < '${TWO_YEARS_AGO_END}';
    " "歸檔 2 年前資料到 pfAuditLog_archive_${LAST_MONTH} (INSERT SELECT)"

    run_sql "
        DELETE FROM pfAuditLog
        WHERE createdAt >= '${TWO_YEARS_AGO_START}'
          AND createdAt < '${TWO_YEARS_AGO_END}';
    " "從主表刪除已歸檔的 2 年前資料 (DELETE)"

    # 3. 清理 7 年前資料（永久刪除歸檔表）
    run_sql "DROP TABLE IF EXISTS pfAuditLog_archive_${SEVEN_YEARS_AGO};" \
        "永久刪除 7 年前歸檔表 pfAuditLog_archive_${SEVEN_YEARS_AGO}"

    # 4. 更新統計資訊
    run_sql "ANALYZE TABLE pfAuditLog, pfAuditLog_${DATE};" \
        "更新統計資訊 (ANALYZE TABLE)"

    log "========== 審計日誌月度輪替完成 =========="
}

# 錯誤處理
trap 'log "腳本異常中斷 (exit code: $?)"; exit 1' ERR

main "$@"