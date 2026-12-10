# osr_DB 初始化

這個目錄建立 OSR 多店家登入架構的 MySQL schema。資料表刻意分成兩層：

- **平台層**：`pfUserInfo`、`pfShopRole`、`pfRoleAuth`、`pfShopControl`
- **店家層**：`shopInfo`、`shopUserInfo`、`userShop`、`shopGuestInvite`

平台層由平台管理者維護；店家層是多店家共用，店家操作不可修改 `shopId`。`shopId` 建立後視為不可變，目前由應用層禁止 UPDATE。

## 快速執行

需要 MySQL 管理員（預設 `root`）密碼：

```bash
./scripts/init_db.sh
```

腳本會依序：

1. 建立 `osr_DB`（`utf8mb4 / utf8mb4_0900_ai_ci`）。
2. 建立 `osr_pyuser`（`localhost` 與 `127.0.0.1`），只給 DML。
3. 建立 8 張 tables。
4. 寫入 5 個角色 seed（含 `guest`）。
5. 用 transaction 插入一組測試資料後 `ROLLBACK`，驗證 FK 與 unique。
6. 驗證 table 數量、角色數量、DB charset、app user 可 DML 但不可 DDL。
7. 印出 `osr_pyuser` 密碼一次，供下一階段寫入 `.env`。

### 非互動執行

```bash
MYSQL_ADMIN_PASSWORD='...' OSR_DB_PASSWORD='...' ./scripts/init_db.sh
```

- `MYSQL_ADMIN_USER`：管理員帳號，預設 `root`
- `MYSQL_ADMIN_PASSWORD`：管理員密碼；也可用 `MYSQL_PWD`
- `OSR_DB_PASSWORD`：`osr_pyuser` 密碼；未提供時會隨機產生

`osr_pyuser` 密碼只允許 `A-Z a-z 0-9 . _ @ % + = : -`，以避免密碼在代入 SQL 時需要額外跳脫。

### 重新執行

`scripts/init_db.sh` 可重複執行：

- `CREATE DATABASE / TABLE IF NOT EXISTS` 不會重建既有結構。
- 角色 seed 使用 `ON DUPLICATE KEY UPDATE`。
- `01_create_user.sql` 會 `ALTER USER`，因此**重新執行會輪替 `osr_pyuser` 密碼**。請同步更新 `.env`。

## 手動執行

若不想用腳本，請把 `01_create_user.sql` 的 `__APP_DB_PASSWORD__` 換成實際密碼後，依序執行：

```bash
mysql -u root -p < db/00_create_database.sql
# 先替換 01_create_user.sql 內的 __APP_DB_PASSWORD__，再執行
mysql -u root -p < db/01_create_user.sql
mysql -u root -p < db/02_schema.sql
mysql -u root -p < db/03_seed_roles.sql
```

不要把實際密碼提交到 git。

## 權限

`osr_pyuser` 只有：

```sql
SELECT, INSERT, UPDATE, DELETE ON osr_DB.*
```

沒有 `CREATE / ALTER / DROP`。schema 由管理員建立；未來若使用 Alembic，建議另建 `osr_migrator` 之類的 migration 帳號，不要擴大應用帳號權限。

`osr_pyuser` 使用 MySQL 8 預設的 `caching_sha2_password`。下一階段接 Python driver 時，請確認 driver 支援這個 plugin（例如 `asyncmy`，或 `PyMySQL` + `cryptography`）；本機 TCP 驗證可用 `mysql --get-server-public-key`。

## 時區：UTC 與 Ledger DB 的隔離

`osr_DB` 的 `DATETIME` 一律以 UTC 儲存。做法是每個 osr 連線執行：

```sql
SET SESSION time_zone = '+00:00';
```

這**只影響該條連線**，不會修改 MySQL 全域 `time_zone`。

`Ledger1_DB` 與 `Ledger13_DB` 在同一個 MySQL 實例，程式依賴 server 預設的 `Asia/Taipei (+08:00)`（使用 `NOW()`、`datetime.now()`、`DATETIME DEFAULT CURRENT_TIMESTAMP`）。因此：

- **不要**執行 `SET GLOBAL time_zone = '+00:00'`
- **不要**修改 `my.cnf` 的 `default-time-zone`
- **不要**更改作業系統時區
- **不要**讓 Ledger 的連線共用 osr 的 UTC session

只要遵守以上原則，`osr_DB` 使用 UTC 不會影響 `Ledger1_DB` / `Ledger13_DB`。

`osr_pyuser` 也只被授權 `osr_DB.*`，無法讀寫 Ledger DB。

## 手動驗證

```bash
# 結構
mysql -u root -p -e "SHOW TABLES FROM osr_DB;"
mysql -u root -p -e "SHOW CREATE TABLE osr_DB.pfShopControl\G"

# 角色
mysql -u root -p -e "SELECT roleId, roleName FROM osr_DB.pfShopRole ORDER BY id;"

# app user 可以 DML
mysql -u osr_pyuser -p -e "SELECT COUNT(*) FROM osr_DB.pfShopRole;"

# app user 不可以 DDL（應失敗）
mysql -u osr_pyuser -p osr_DB -e "CREATE TABLE _should_fail (id INT);"

# 時區
mysql -u osr_pyuser -p -e "SET time_zone='+00:00'; SELECT @@session.time_zone, NOW(), UTC_TIMESTAMP();"
```

## 資料表摘要

| Table | 用途 |
|---|---|
| `pfUserInfo` | 平台管理者；支援帳密與 LINE 登入 |
| `pfShopRole` | 店家角色目錄（guest / manager / FOH / cashier / host） |
| `pfRoleAuth` | 角色可執行哪些程式 |
| `pfShopControl` | 店家控制資料（平台維護） |
| `shopInfo` | 店家資訊（1:1 對應 `pfShopControl`） |
| `shopUserInfo` | 店家員工資料與預設店家/角色 |
| `userShop` | 員工所屬店家；一人可在多店，每店一個角色 |
| `shopGuestInvite` | 訪客加入店家的邀請碼與店長審核狀態 |

`pfShopRole.roleId`、`pfShopControl.shopId`、`pfUserInfo.userId`、`lineId`、`programName` 使用 `ascii_bin`，其餘文字使用 `utf8mb4_0900_ai_ci`。

## 初始平台管理者

本階段只建立 schema，不建立初始平台管理者帳號。下一階段會用 Argon2 建立帳號，`userPasswd` 欄位已預留 `VARCHAR(255)`。
