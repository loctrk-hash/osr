#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB_DIR="$ROOT_DIR/db"
MYSQL_BIN="${MYSQL_BIN:-mysql}"

DB_NAME="osr_DB"
APP_USER="osr_pyuser"

ADMIN_USER="${MYSQL_ADMIN_USER:-root}"
ADMIN_PW="${MYSQL_ADMIN_PASSWORD:-${MYSQL_PWD:-}}"
APP_PW="${OSR_DB_PASSWORD:-}"

# Platform manager default password (fixed as per spec)
PLAT_MGR_PW="platManager"

die() {
  echo "error: $*" >&2
  exit 1
}

command -v "$MYSQL_BIN" >/dev/null 2>&1 || die "mysql client not found: $MYSQL_BIN"

for file in 00_create_database.sql 01_create_user.sql 02_schema.sql 03_seed_roles.sql 04_seed_platform.sql 05_migration_add_deleted_at.sql 06_audit_log.sql 07_audit_log_archive.sql; do
  [[ -f "$DB_DIR/$file" ]] || die "missing SQL file: $DB_DIR/$file"
done

if [[ -z "$ADMIN_PW" ]]; then
  [[ -t 0 ]] || die "non-interactive shell: set MYSQL_ADMIN_PASSWORD (or MYSQL_PWD)"
  read -r -s -p "MySQL admin password for '$ADMIN_USER': " ADMIN_PW
  echo
fi
[[ -n "$ADMIN_PW" ]] || die "admin password is empty"

if [[ -z "$APP_PW" && -t 0 ]]; then
  read -r -s -p "Password for $APP_USER (leave empty to generate): " APP_PW
  echo
fi

if [[ -z "$APP_PW" ]]; then
  if command -v openssl >/dev/null 2>&1; then
    APP_PW="$(openssl rand -hex 24)"
  elif command -v python3 >/dev/null 2>&1; then
    APP_PW="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  else
    die "cannot generate a password: install openssl or python3, or set OSR_DB_PASSWORD"
  fi
fi

[[ "$APP_PW" =~ ^[A-Za-z0-9._@%+=:-]+$ ]] || die \
  "password may contain only A-Z a-z 0-9 . _ @ % + = : - (so it can be safely substituted into SQL)"

# Generate Argon2id hash for platform manager default password
echo "==> generating platform manager password hash"
# Prefer the project virtualenv: argon2-cffi is a project dependency.
PYTHON_BIN="python3"
if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
    PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
elif [[ -x "$ROOT_DIR/.venv/bin/python3" ]]; then
    PYTHON_BIN="$ROOT_DIR/.venv/bin/python3"
fi
[[ -x "$PYTHON_BIN" ]] || command -v "$PYTHON_BIN" >/dev/null 2>&1 || die "python3 is required to generate the Argon2 hash"

"$PYTHON_BIN" -c "import argon2" >/dev/null 2>&1 || die \
  "argon2-cffi is not installed for $PYTHON_BIN; run: .venv/bin/pip install -r requirements.txt"

PLAT_MGR_HASH=$("$PYTHON_BIN" -c "
import argon2
ph = argon2.PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=argon2.Type.ID,
)
print(ph.hash('$PLAT_MGR_PW'))
")
[[ -n "$PLAT_MGR_HASH" ]] || die "failed to generate platform manager hash"

mysql_admin() {
  MYSQL_PWD="$ADMIN_PW" "$MYSQL_BIN" --default-character-set=utf8mb4 \
    -u "$ADMIN_USER" "$@"
}

mysql_app() {
  MYSQL_PWD="$APP_PW" "$MYSQL_BIN" --default-character-set=utf8mb4 \
    --protocol=TCP -h 127.0.0.1 --get-server-public-key -u "$APP_USER" "$@"
}

mysql_admin -e "SELECT 1;" >/dev/null || die "cannot connect to MySQL as '$ADMIN_USER'"

echo "==> MySQL version"
mysql_admin -e "SELECT VERSION() AS version;"

echo "==> creating database $DB_NAME"
mysql_admin <"$DB_DIR/00_create_database.sql"

echo "==> creating application user $APP_USER"
sed "s/__APP_DB_PASSWORD__/${APP_PW}/g" "$DB_DIR/01_create_user.sql" | mysql_admin

echo "==> creating tables"
mysql_admin <"$DB_DIR/02_schema.sql"

echo "==> seeding roles"
mysql_admin <"$DB_DIR/03_seed_roles.sql"

echo "==> seeding platform manager"
sed "s|__PLAT_MANAGER_HASH__|${PLAT_MGR_HASH}|g" "$DB_DIR/04_seed_platform.sql" | mysql_admin

echo "==> applying migration: add deletedAt to pfShopControl"
mysql_admin <"$DB_DIR/05_migration_add_deleted_at.sql"

echo "==> creating audit log table"
mysql_admin <"$DB_DIR/06_audit_log.sql"

echo "==> creating audit log archive table structure reference"
mysql_admin <"$DB_DIR/07_audit_log_archive.sql"

echo "==> smoke test (rolled back)"
mysql_admin "$DB_NAME" <<'SQL'
START TRANSACTION;
INSERT INTO pfShopControl (shopId, contact1)
  VALUES ('00000000000000000000000000000001', 'script-test');
INSERT INTO shopInfo (shopId, shopName)
  VALUES ('00000000000000000000000000000001', 'script-test');
INSERT INTO shopUserInfo (lineId, nickName, defaultShop, defaultRole)
  VALUES ('Utest_script_smoke', 'script-test',
          '00000000000000000000000000000001', 'manager');
INSERT INTO userShop (shopUserId, shopId, roleId)
  VALUES (LAST_INSERT_ID(),
          '00000000000000000000000000000001', 'manager');
INSERT INTO shopGuestInvite
        (shopId, inviterLineId, inviteCode, expiredAt, requestedRoleId, state)
  VALUES ('00000000000000000000000000000001', 'Utest_script_smoke', 'SMOKEINV',
          UTC_TIMESTAMP() + INTERVAL 7 DAY, 'manager', 'awaiting_guest');
ROLLBACK;
SQL

echo "==> verifying schema"
TABLE_COUNT="$(mysql_admin -N -B -e \
  "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='${DB_NAME}';")"
[[ "$TABLE_COUNT" == "9" ]] || die "expected 9 tables in $DB_NAME, found $TABLE_COUNT"

ROLE_COUNT="$(mysql_admin -N -B -e "SELECT COUNT(*) FROM ${DB_NAME}.pfShopRole;")"
[[ "$ROLE_COUNT" == "5" ]] || die "expected 5 seeded roles, found $ROLE_COUNT"

ROLE_AUTH_COUNT="$(mysql_admin -N -B -e "SELECT COUNT(*) FROM ${DB_NAME}.pfRoleAuth;")"
[[ "$ROLE_AUTH_COUNT" == "16" ]] || die "expected 16 seeded role auth entries, found $ROLE_AUTH_COUNT"

PLAT_MGR_EXISTS="$(mysql_admin -N -B -e "SELECT COUNT(*) FROM ${DB_NAME}.pfUserInfo WHERE userId='platManager' AND isActive=1;")"
[[ "$PLAT_MGR_EXISTS" == "1" ]] || die "platform manager 'platManager' not found or not active"

DELETED_AT_EXISTS="$(mysql_admin -N -B -e "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='${DB_NAME}' AND table_name='pfShopControl' AND column_name='deletedAt';")"
[[ "$DELETED_AT_EXISTS" == "1" ]] || die "pfShopControl.deletedAt column not found"

DB_CHARSET="$(mysql_admin -N -B -e \
  "SELECT CONCAT(default_character_set_name, '/', default_collation_name) FROM information_schema.schemata WHERE schema_name='${DB_NAME}';")"
[[ "$DB_CHARSET" == "utf8mb4/utf8mb4_0900_ai_ci" ]] \
  || die "unexpected charset/collation for $DB_NAME: $DB_CHARSET"

echo "==> application user checks"
mysql_app -N -B -e "SELECT COUNT(*) FROM ${DB_NAME}.pfShopRole;" >/dev/null \
  || die "cannot query as $APP_USER over TCP"
echo "    dml connection: ok"

if mysql_app -e "CREATE TABLE ${DB_NAME}._should_fail (id INT);" >/dev/null 2>&1; then
  mysql_admin -e "DROP TABLE IF EXISTS ${DB_NAME}._should_fail;" || true
  die "application user unexpectedly has DDL privileges"
fi
echo "    ddl denial: ok"

echo "==> time zone check (osr connection)"
mysql_app -N -B -e \
  "SET SESSION time_zone='+00:00'; SELECT CONCAT(@@session.time_zone, ' | NOW=', NOW(), ' | UTC=', UTC_TIMESTAMP());"

echo "==> global time zone (must remain unchanged for Ledger1_DB / Ledger13_DB)"
mysql_admin -N -B -e \
  "SELECT CONCAT(@@global.time_zone, ' | NOW=', NOW(), ' | UTC=', UTC_TIMESTAMP());"

cat <<EOF

Done.

Save this password for the next phase (for example as MYSQL_PASSWORD in .env):
  host:     127.0.0.1
  database: ${DB_NAME}
  user:     ${APP_USER}
  password: ${APP_PW}

Notes:
  - ${DB_NAME} stores DATETIME values as UTC. Every osr application connection
    must run: SET time_zone = '+00:00';
  - This script only changes its own MySQL session. It does not change
    @@global.time_zone, so Ledger1_DB and Ledger13_DB keep the server default
    (Asia/Taipei).
  - Re-running this script rotates the ${APP_USER} password.
EOF
