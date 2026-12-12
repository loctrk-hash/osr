# AGENTS.md

## 專案狀態

- Python 3.12 + FastAPI async 後端，作為 LINE Messaging API Webhook 接收端，預設監聽 `0.0.0.0:3030`。
- Redis 用於使用者資料、Webhook 去重、follow 次數統計與瀏覽器 session；dev server 為 `127.0.0.1:6379`、無密碼。
- MySQL 8.0（`osr_DB`）由 Python app 以 `aiomysql` 做最小整合（連線池；每連線設定 `SET time_zone = '+00:00'`）。Phase 1 已在 `follow`/訊息/postback 統一 ensure 中查/建 `shopUserInfo`（新使用者預設 `defaultRole='guest'`），並依 role 綁定 Rich Menu。Phase 3 提供邀請碼加入店家（Bot 互動流程）與店長審核 API（LIFF access token 驗證）。尚未引入 ORM/Alembic。
- 已建立 5 種角色 Rich Menu（guest / manager / FOH / cashier / host），定義在 `app/services/rich_menu_definitions.py`，圖片在 `assets/rich_menus/`，由 `scripts/rich_menu.py` 管理。guest 為全體預設 Rich Menu；guest 選單含「輸入邀請碼」「掃描 QRcode」（掃描尚未開放）。
- 設定一律從 `.env` 讀取（`app/config.py`，pydantic-settings）。`.env` 不進 git；修改 `.env.example` 時請同步更新 `Readme.md`。
- 對外 HTTPS 由 ngrok 提供，隧道指向 `localhost:3030`。
- Webhook 事件：`follow`、`unfollow`、`message`、`postback`。`message` 會先處理邀請碼對話（若進行中）或回覆 `test` / `ping`；其他文字忽略。`follow` / `message` / `postback` 皆會統一 ensure（best-effort）。`postback` 處理 `osr:rm:invite_code`、`osr:rm:scan_qr` 及其他選單項目的回覆。

## 常用指令

```bash
# 建立環境
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# 測試
.venv/bin/pytest -q

# 初始化 MySQL schema（需要 MySQL root 密碼）
./scripts/init_db.sh

# 啟動 / 停止 / 重啟 / 狀態 / 看 log
./scripts/dev.sh start
./scripts/dev.sh stop
./scripts/dev.sh restart
./scripts/dev.sh status
./scripts/dev.sh logs

# 健康檢查
curl -sS http://127.0.0.1:3030/healthz

# Rich Menu（建立前可先 --dry-run）
.venv/bin/python scripts/rich_menu.py images
.venv/bin/python scripts/rich_menu.py create --dry-run
.venv/bin/python scripts/rich_menu.py create
.venv/bin/python scripts/rich_menu.py list
.venv/bin/python scripts/rich_menu.py delete --yes

# Phase 2：列出 guest / 新店開店並指派 manager（無平台管理時的測試繞過）
.venv/bin/python scripts/list_guests.py
.venv/bin/python scripts/onboard_new_shop.py --owner-line-uid U... --shop-id shop001 --shop-name "範例店" --contact1 "聯絡人" --dry-run
.venv/bin/python scripts/onboard_new_shop.py --owner-line-uid U... --shop-id shop001 --shop-name "範例店" --contact1 "聯絡人"

# 模擬 LINE follow 事件（需 .env 內有 LINE_CHANNEL_SECRET）
.venv/bin/python scripts/simulate_follow.py
```

**測試多店切換（繞過平台管理）**：用 `onboard_new_shop.py` 把同一個 `lineId` 指派到多間店（每次不同 `shopId`），或手動在 DB 插入 `userShop`；重建 Rich Menu 後，該用戶點「切換店家」會出現 Quick Reply。

## 慣例

- 所有 Redis key 都必須加上 `REDIS_PREFIX`，不可直接使用裸 key。
- LINE Webhook 必須使用原始 request body 驗證 `X-Line-Signature`，不可先重新序列化 JSON。
- 不要記錄 channel secret、access token 或 reply token。
- 新增事件處理請放在 `app/line/handlers.py`；Webhook 路由只負責驗簽、去重與分派。
- Rich Menu 的 area、label、postback key 集中在 `app/services/rich_menu_definitions.py`，不要在其他地方硬寫 bounds 或重複定義。
- 平台管理後台（`/admin`）的 HTML 路由集中在 `app/routers/admin.py`，樣板在 `app/templates/`、樣式在 `app/static/admin.css`；新增頁面請沿用 `base.html` 與 `_render()`（自動帶入 CSRF token 與 flash）。HTML 頁面未登入時導向 `/admin/login`，不要回 401 JSON。
- `/admin` 與 `/api/platform/*` 都呼叫 `app/services/platform_service.py`，不要在 router 直接寫 SQL；POST 成功後一律 `303` 轉址（PRG），避免重新整理重送。
- **員工查詢（`/admin/staff`、`/api/platform/staff`）**：以 `shopUserInfo` 為主表 LEFT JOIN `userShop`，支援三種訪客模式：
  - `guestOnly=true`：只顯示 roleId='guest' 或 defaultRole='guest'（含無店家者）
  - `includeGuests=true`：包含未加入店家的 guest
  - 預設：只顯示有 `userShop` 記錄的員工
- **狀態顯示優先序**：`userActive=0` →「帳號停用」；有 `shopId` →看 `linkActive`；無 `shopId` 且 `userActive=1` →「啟用」
- Rich Menu 圖片上傳必須使用 `LINE_API_DATA_BASE_URL`（`https://api-data.line.me`）；一般 Messaging API 使用 `LINE_API_BASE_URL`。
- Rich Menu 尚未實作的項目由 `handle_postback()` 回覆選單文字；「切換店家」使用 Quick Reply（`osr:rm:switch_shop` / `osr:rm:switch_shop:confirm:*`）在 `app/line/handlers.py` 處理。新增功能時在 handler 補上處理，不要改回 message action。
- 重建 Rich Menu 會使既有 per-user 綁定失效；變更選單後需讓使用者重新觸發 follow / `test` / `ping`，或日後實作批次 relink。
- `SHOP_WEB_BASE_URL` 為空時，「進入店內」會退回 postback 並回覆文字；設定網址後需重新執行 `scripts/rich_menu.py create`。
- profile 查詢、回覆訊息等背景工作使用 `BackgroundTasks`，避免阻塞 Webhook 回應；這類工作屬於 best-effort，遺失時可重送事件。
- 測試指令 `test` / `ping` 由 `handle_message()` 處理，會更新 Redis 使用者資料並回覆目前時間與 `WELCOME_MESSAGE`。
- 依賴版本固定在 `requirements.txt` 與 `requirements-dev.txt`，新增依賴後請同步更新。Pillow 只在開發環境產生 Rich Menu 圖片；產出的 PNG 需進版控。
- 目前未設定 lint / typecheck 指令；不要宣稱專案有這些工具。

## MySQL / osr_DB

- Schema SQL 放在 `db/`，依序為 `00_create_database.sql`、`01_create_user.sql`、`02_schema.sql`、`03_seed_roles.sql`；說明在 `db/README.md`。
- `scripts/init_db.sh` 會建立 `osr_DB`、`osr_pyuser`、8 張 tables、角色 seed（含 `guest`），並執行 transaction smoke test 與權限檢查。可重複執行，但會輪替 `osr_pyuser` 密碼。
- `osr_pyuser` 只有 `SELECT / INSERT / UPDATE / DELETE`，沒有 DDL；schema 由 MySQL 管理員或未來的 migration 帳號處理。
- 平台層 tables：`pfUserInfo`、`pfShopRole`、`pfRoleAuth`、`pfShopControl`。店家層 tables：`shopInfo`、`shopUserInfo`、`userShop`、`shopGuestInvite`。
- 平台層 tables 只有平台管理者會操作；店家層 tables 是多店家共用，店家操作不可修改 `shopId`。`shopId` 建立後視為不可變，應用層的 update DTO 不可暴露 `shopId`。
- 識別碼欄位（`userId`、`lineId`、`shopId`、`roleId`、`programName`）使用 `ascii_bin`；FK 兩側的 charset / collation 必須完全一致。
- `pfRoleAuth` 沒有 `roleName`；角色名稱一律 join `pfShopRole`。
- `osr_DB` 的 `DATETIME` 以 UTC 儲存；每個 app 連線必須執行 `SET time_zone = '+00:00'`（Python 端於連線池/查詢時設定）。
- **不要**修改 MySQL global `time_zone` 或 `my.cnf` 的 `default-time-zone`，也不要更改作業系統時區。同一實例的 `Ledger1_DB` / `Ledger13_DB` 依賴 `Asia/Taipei (+08:00)`。
- 初始平台管理者尚未建立；下一階段使用 Argon2，`pfUserInfo.userPasswd` 已預留 `VARCHAR(255)`。
- MySQL 連線與 Rich Menu / 邀請碼相關環境變數需同步維護於 `.env.example` 與 `Readme.md`。

## 邀請碼（Phase 3）

- `shopGuestInvite.state`：`awaiting_guest` → `submitted` → `approved | rejected`。
- 建立邀請碼時由店長指定 `requestedRoleId`；核准時可改選最終 `roleId`（`POST /api/owner/invites/{id}/approve`）。
- 核准時 `nickName` 僅在 `shopUserInfo.nickName` 為 NULL 時填入，不覆寫既有值；`defaultShop/defaultRole` 僅在兩者皆為 NULL 時設定（規則 8b）。
- 店長 Web API 使用 LIFF access token（`Authorization: Bearer ...`），後端呼叫 `GET https://api.line.me/v2/profile` 解析 lineId，再驗證該店家 manager 權限。
- LINE 對話狀態存 Redis，key 為 `{REDIS_PREFIX}invite_conv:{lineUserId}`（Hash），包含 `step`、`code`、`nickname`；TTL 由 `INVITE_CONVERSATION_TTL_SECONDS` 控制。
- guest「掃描 QRcode」目前回覆「尚未開放」（Phase 3B）。

## 審計日誌 (`pfAuditLog`)

- 所有平台關鍵操作自動記錄至 `pfAuditLog`：建立/更新/停用/啟用帳號、密碼重設/變更、登入/登出、店家 CRUD、店長指派/移除/更換、角色權限變更。
- 記錄欄位：操作者（userId、名稱、等級、IP、UA）、目標、動作、舊值/新值（JSON）、請求ID、時間戳。
- 不記錄密碼明文；`password_reset` 只記 `password_reset: true`，`password_change` 只記 `password_changed: true`。
- 查詢 API：`GET /api/platform/audit` 支援多維篩選（操作者、目標類型/ID、動作、日期範圍）、分頁。
- 匯出 CSV：`GET /admin/audit/export` 支援相同篩選條件。
- Admin UI：`/admin/audit` 提供篩選、分頁、詳情 Modal（JSON 語法高亮）、匯出 CSV。
- 僅 `userLevel >= 90` (超管) 可存取 `/admin/audit` 與 `/api/platform/audit*`。
- 所有寫入透過 `app/services/audit_service.py` 的便利函數：`log_account_create/update/deactivate/password_reset`、`log_login/logout`、`log_manager_assign/remove`、`log_role_auth_change`。

### 保留策略與自動清理（Phase 4）

- **三層架構**：Hot (0-3月，主表) → Warm (3月-2年，月度分表 `pfAuditLog_YYYYMM`) → Cold (2-7年，歸檔表 `pfAuditLog_archive_YYYYMM`) → 刪除 (>7年，DROP TABLE)。
- **歸檔表不壓縮**，結構與主表相同，保持可查詢；使用 `INSERT ... SELECT + DELETE` **MOVE** 方式遷移。
- **自動化排程**：`scripts/audit_rotation.sh` 每月 1 號 02:00 執行（crontab：`0 2 1 * * /opt/osr/scripts/audit_rotation.sh`）。
- **永久刪除**：由同一支腳本直接 `DROP TABLE pfAuditLog_archive_YYYYMM`（7 年前資料），瞬間完成，無需 `OPTIMIZE TABLE`。
- **告警閾值**：當月分表 > 500MB/1GB、總筆數 > 5000萬/1億、清理失敗即通知、歸檔表總大小 > **3GB/10GB**。
- **手動補救**：異常時可手動 `DELETE + OPTIMIZE TABLE`，但常態由腳本自動處理。
