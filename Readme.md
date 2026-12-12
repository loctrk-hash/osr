# OSR LINE Webhook

以 Python async 建立的 LINE Messaging API Webhook 後端。使用者加入官方帳號（follow）後，會收到 `welcome` 訊息；在聊天室傳送 `test` 或 `ping` 可取得目前時間與 `welcome`。使用者資料、Webhook 去重紀錄、follow 次數與瀏覽器 session 都存在 Redis。

另外提供多店家登入架構的 MySQL schema（`osr_DB`）。目前是初始建置階段：DB、DB user、8 張 tables 與 SQL 腳本已完成，Python app 已接入 MySQL 最小讀寫，並實作邀請碼加入店家、店長 Web 審核 API 與平台管理後台（Phase 3）。

平台管理後台位於 `/admin`（Jinja2 伺服器端渲染），提供店家建立/軟刪除、店長指派、員工查詢、角色權限維護與平台帳號改密碼；同一組功能也有 `/api/platform/*` JSON API。

依角色提供 5 種 Rich Menu（guest / manager / FOH / cashier / host），由 `scripts/rich_menu.py` 建立與管理。尚未實作的選單項目會由 Webhook 回覆該項目文字。

## 技術棧

| 元件 | 用途 |
|---|---|
| Python 3.12 + FastAPI + uvicorn | HTTP server（預設 `0.0.0.0:3030`） |
| Redis 7 + `redis.asyncio` | 使用者資料、事件去重、session |
| MySQL 8.0 | 多店家登入架構 schema（`osr_DB`，Python 以 `aiomysql` 做最小讀寫） |
| httpx | 呼叫 LINE Reply / Profile / Rich Menu API |
| Jinja2 + python-multipart | 平台管理後台 `/admin`（伺服器端渲染與表單） |
| pydantic-settings | 從 `.env` 讀取設定 |
| pytest + fakeredis | 單元測試，不碰正式 Redis |
| Pillow（dev） | 產生 Rich Menu 圖片 |

## 專案結構

```
app/
├── main.py            # FastAPI app factory、lifespan、狀態頁
├── config.py          # .env 設定
├── deps.py            # FastAPI dependencies
├── mysql.py           # aiomysql pool
├── redis_client.py    # Redis async client
├── session.py         # Redis-backed session middleware
├── line/
│   ├── security.py    # X-Line-Signature 驗證
│   ├── client.py      # LINE API client
│   └── handlers.py    # follow / unfollow / message / postback 處理
├── services/
│   ├── rich_menu_definitions.py  # 5 種 Rich Menu 的單一定義
│   ├── rich_menu_image.py        # Pillow 圖片產生
│   ├── rich_menu_service.py      # role -> Rich Menu ID
│   ├── shop_user_service.py      # shopUserInfo 查/建
│   ├── invite_service.py         # 邀請碼建立/提交/審核（Phase 3）
│   ├── platform_auth.py          # 平台管理員 Argon2 驗證/改密碼
│   ├── platform_service.py       # 平台店家/店長/員工/權限（Phase 3）
│   └── web_auth.py               # LIFF access token -> lineId（Phase 3）
├── routers/
│   ├── webhook.py     # POST /webhook
│   ├── owner_invites.py # 店長邀請碼審核 API（Phase 3）
│   ├── platform_auth.py # 平台登入 / 登出 / 改密碼
│   ├── platform_shops.py # 平台店家與店長 API
│   ├── platform_staff.py # 平台員工查詢 API
│   ├── platform_roles.py # 平台角色與 pfRoleAuth API
│   ├── admin.py       # /admin HTML 管理後台（Jinja2）
│   └── health.py      # GET /healthz
├── templates/         # /admin 頁面樣板
└── static/admin.css   # /admin 樣式
assets/
└── rich_menus/        # 5 張 2500x1686 PNG（可替換設計）
db/
├── 00_create_database.sql
├── 01_create_user.sql        # 密碼由 init_db.sh 代入
├── 02_schema.sql
├── 03_seed_roles.sql
└── README.md
scripts/
├── dev.sh             # 啟動 / 停止 / log
├── init_db.sh         # 建立 osr_DB / osr_pyuser / tables
├── rich_menu.py       # 建立 / 列出 / 刪除 Rich Menu
├── list_guests.py     # 列出待指派的 guest（Phase 2）
├── onboard_new_shop.py # 新店開店＋指派 manager（Phase 2）
└── simulate_follow.py # 送出帶簽章的測試事件
tests/                 # pytest
```

## 快速開始

```bash
cd /home/darius/vscode_prj/osr

python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# 第一次使用：複製範例並填入 LINE 憑證
cp .env.example .env
$EDITOR .env
```

至少要在 `.env` 填入：

```dotenv
LINE_CHANNEL_SECRET=...
LINE_CHANNEL_ACCESS_TOKEN=...
```

啟動服務：

```bash
./scripts/dev.sh start     # 背景執行，log 寫到 logs/osr.log
./scripts/dev.sh status
./scripts/dev.sh logs      # tail -f
./scripts/dev.sh restart   # 修改 .env 後重啟
./scripts/dev.sh stop
```

健康檢查：

```bash
curl -sS http://127.0.0.1:3030/healthz
# {"status":"ok","redis":"ok"}
```

## 常用指令

```bash
# 測試
.venv/bin/pytest -q

# 初始化 MySQL schema（需 MySQL 管理員密碼；會建立 osr_DB / osr_pyuser / tables / 角色 seed）
./scripts/init_db.sh

# 啟動 / 停止 / 重啟 / 狀態 / 看 log
./scripts/dev.sh start
./scripts/dev.sh stop
./scripts/dev.sh restart
./scripts/dev.sh status
./scripts/dev.sh logs

# 健康檢查
curl -sS http://127.0.0.1:3030/healthz

# 模擬 LINE follow 事件（需 .env 內有 LINE_CHANNEL_SECRET）
.venv/bin/python scripts/simulate_follow.py

# Rich Menu（建立前可先 --dry-run）
.venv/bin/python scripts/rich_menu.py images
.venv/bin/python scripts/rich_menu.py create --dry-run
.venv/bin/python scripts/rich_menu.py create
.venv/bin/python scripts/rich_menu.py list
.venv/bin/python scripts/rich_menu.py delete --yes

# Phase 2：列出待指派的 guest（找 owner 的 LINE uid）
.venv/bin/python scripts/list_guests.py
.venv/bin/python scripts/list_guests.py --limit 50

# Phase 2：新店開店並把既有 guest 指派為 manager
# 先加 --dry-run 只檢查前置條件、印出預計寫入內容（不會寫 DB）
.venv/bin/python scripts/onboard_new_shop.py \
  --owner-line-uid Uxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx \
  --shop-id shop001 \
  --shop-name "範例店" \
  --contact1 "聯絡人" \
  --dry-run

.venv/bin/python scripts/onboard_new_shop.py \
  --owner-line-uid Uxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx \
  --shop-id shop001 \
  --shop-name "範例店" \
  --contact1 "聯絡人" \
  [--boss-name "店主"] [--boss-tel "0912345678"] \
  [--contact2 "備用聯絡"] [--shop-tel "02-12345678"] [--shop-addr "台北市..."]
```

`scripts/onboard_new_shop.py` 會在同一個 transaction 內：建立 `pfShopControl` 與 `shopInfo`、在 `userShop` 建立 `manager` 關聯，並依規則只在 `shopUserInfo.defaultShop/defaultRole` 皆為 NULL 時填入；若已有預設店家則不覆寫（多店情境請之後用切換店家功能）。執行後 owner 下次互動會重新讀取角色並綁定 manager Rich Menu（需已設定 `RICH_MENU_ID_MANAGER`）。

`--dry-run` 只驗證 owner 是否存在、`shopId` 是否重複、`manager` 角色是否存在，並列出預計的 `pfShopControl` / `shopInfo` / `userShop` / `defaultShop/defaultRole` 變更；確認無誤後再拿掉 `--dry-run` 執行真正寫入。

## 設定項目（`.env`）

| 變數 | 預設值 | 說明 |
|---|---|---|
| `LINE_CHANNEL_SECRET` | 空 | Messaging API channel secret，用於驗證簽章 |
| `LINE_CHANNEL_ACCESS_TOKEN` | 空 | Long-lived channel access token |
| `LINE_API_BASE_URL` | `https://api.line.me` | LINE API 位址 |
| `LINE_API_DATA_BASE_URL` | `https://api-data.line.me` | Rich Menu 圖片上傳用的 data API 位址 |
| `REDIS_HOST` | `127.0.0.1` | Redis 主機 |
| `REDIS_PORT` | `6379` | Redis 連接埠 |
| `REDIS_PASSWORD` | 空 | 目前 dev server 的 Redis 無密碼 |
| `REDIS_PREFIX` | `osr:` | 所有 key 的前綴，會自動補上結尾 `:` |
| `APP_HOST` | `0.0.0.0` | uvicorn 綁定位址 |
| `APP_PORT` | `3030` | uvicorn 連接埠 |
| `WELCOME_MESSAGE` | `welcome` | follow 事件的自動回覆文字 |
| `SESSION_TTL_SECONDS` | `86400` | Redis session TTL |
| `USER_DATA_TTL_SECONDS` | `7776000` | 使用者資料 TTL（90 天） |
| `WEBHOOK_DEDUPE_TTL_SECONDS` | `600` | Webhook 去重 TTL |
| `LOG_LEVEL` | `INFO` | log 等級 |
| `MYSQL_HOST` | `127.0.0.1` | MySQL 主機（osr_DB） |
| `MYSQL_PORT` | `3306` | MySQL 連接埠 |
| `MYSQL_USER` | `osr_pyuser` | MySQL 使用者（僅 DML） |
| `MYSQL_PASSWORD` | 空 | MySQL 密碼 |
| `MYSQL_DATABASE` | `osr_DB` | 資料庫名稱 |
| `RICH_MENU_ID_GUEST` | 空 | guest 角色對應的 Rich Menu ID（未設定則不綁定） |
| `RICH_MENU_ID_MANAGER` | 空 | manager 角色對應的 Rich Menu ID |
| `RICH_MENU_ID_FOH` | 空 | FOH 角色對應的 Rich Menu ID |
| `RICH_MENU_ID_CASHIER` | 空 | cashier 角色對應的 Rich Menu ID |
| `RICH_MENU_ID_HOST` | 空 | host 角色對應的 Rich Menu ID |
| `SHOP_WEB_BASE_URL` | 空 | 「進入店內」開啟的網址；空值時改為回覆「進入店內」 |
| `INVITE_CODE_TTL_DAYS` | `7` | 邀請碼有效天數（建立時可另行指定） |
| `INVITE_CODE_LENGTH` | `8` | 邀請碼長度（字母不含 0/O/1/I） |
| `INVITE_CONVERSATION_TTL_SECONDS` | `600` | LINE 邀請碼對話狀態 TTL（秒） |
| `PLATFORM_SESSION_TTL_SECONDS` | `86400` | 平台管理員 Web session TTL（秒） |
| `PLATFORM_ARGON2_MEMORY_COST` | `65536` | 平台管理員密碼 Argon2id memory cost（KB） |
| `PLATFORM_ARGON2_TIME_COST` | `3` | 平台管理員密碼 Argon2id time cost |
| `PLATFORM_ARGON2_PARALLELISM` | `4` | 平台管理員密碼 Argon2id parallelism |

`.env` 已被 `.gitignore` 忽略，請勿提交。

MySQL 連線設定可於 `.env` 設定（Phase 1 已接入 Python，最小連線）。修改 `.env` 後請重新啟動服務：`./scripts/dev.sh restart`。

## Rich Menu

Rich Menu 的唯一定義在 `app/services/rich_menu_definitions.py`，圖片由 `app/services/rich_menu_image.py` 以 Pillow 產生到 `assets/rich_menus/`。

| 角色 | 可點選項目（3 欄 × 2 列，其餘空白） |
|---|---|
| `guest` | 輸入邀請碼、掃描 QRcode |
| `manager` | 進入店內、訂單拍照、切換店家 |
| `FOH` | 進入店內、訂單拍照、切換店家 |
| `cashier` | 進入店內、結帳、切換店家 |
| `host` | 進入店內、訂單拍照、切換店家 |

- `進入店內` 是 URI action，開啟 `SHOP_WEB_BASE_URL`。
- 其他項目使用 postback（`osr:rm:<key>`）。目前尚未實作的項目（如「訂單拍照」、「結帳」）會由 Webhook 回覆該項目文字；「切換店家」會以 Quick Reply 顯示可切換店家清單，選擇後更新 `defaultShop/defaultRole` 並重新綁定 Rich Menu。
- `SHOP_WEB_BASE_URL` 為空時，「進入店內」也會退回 postback 並回覆 `進入店內`。

### 建立與管理

```bash
# 重新產生 5 張 PNG（需要 Pillow，僅開發環境）
.venv/bin/python scripts/rich_menu.py images

# 預覽要建立/刪除的內容，不呼叫建立 API、不改 .env
.venv/bin/python scripts/rich_menu.py create --dry-run

# 建立 5 個 Rich Menu、上傳圖片、把 guest 設為預設、寫回 .env
.venv/bin/python scripts/rich_menu.py create

# 列出 LINE 上的 Rich Menu 與 .env 內的 ID
.venv/bin/python scripts/rich_menu.py list

# 刪除 osr_richmenu_* 並清空 .env 內的 ID（需 --yes）
.venv/bin/python scripts/rich_menu.py delete --yes
```

`create` 會先刪除名稱同為 `osr_richmenu_*` 的舊選單再重建，並備份 `.env` 為 `.env.bak`。完成後需重啟服務：

```bash
./scripts/dev.sh restart
```

注意事項：

- 重建 Rich Menu 會讓既有使用者的 per-user 綁定失效；使用者需再次觸發 follow / `test` / `ping` 才會重新綁定。guest 已設為全體預設，可降低影響。
- Rich Menu 的 area 建立後無法修改；變更 `SHOP_WEB_BASE_URL`、選單項目或圖片後，請重新執行 `create`。
- 圖片必須是 2500×1686、不超過 1MB；目前產出的 PNG 約 37–55KB。
- Pillow 只在開發環境需要；`assets/rich_menus/*.png` 已納入版控，可直接替換設計後再 `create`。
- 預設字型為 Noto Sans CJK；找不到時可用 `--font /path/to/font.otf` 或 `RICH_MENU_FONT_PATH` 指定。

## MySQL 資料庫 (Phase 1 已接入 Python 最小讀寫)

MySQL schema 由 `db/` 下的 SQL 腳本建立與管理；Python app 以 `aiomysql` 做最小讀寫。需要建立或重建 schema 時執行：

```bash
./scripts/init_db.sh
```

腳本需要 MySQL 管理員（預設 `root`）密碼，會依序建立：

- `osr_DB`（`utf8mb4 / utf8mb4_0900_ai_ci`）
- `osr_pyuser`（`localhost` 與 `127.0.0.1`，只給 DML）
- 8 張 tables
- 5 個角色 seed（含 guest）
- 一組 transaction smoke test（執行後 rollback）

完成後會印出 `osr_pyuser` 密碼一次，請保留作為 Python app 的 `MYSQL_PASSWORD`。腳本可重複執行，但重新執行會輪替 `osr_pyuser` 密碼。

### 資料表

| Table | 用途 |
|---|---|
| `pfUserInfo` | 平台管理者；支援帳密與 LINE 登入 |
| `pfShopRole` | 店家角色目錄（guest / manager / FOH / cashier / host） |
| `pfRoleAuth` | 角色可執行哪些程式 |
| `pfShopControl` | 店家控制資料（平台維護） |
| `shopInfo` | 店家資訊（1:1 對應 `pfShopControl`） |
| `shopUserInfo` | 店家員工資料與預設店家/角色 |
| `userShop` | 員工所屬店家；一人可在多店，每店一個角色 |
| `shopGuestInvite` | 訪客加入店家的邀請碼、提交資料與店長審核狀態 |

平台層 tables 只有平台管理者會操作；店家層 tables 是多店家共用，店家操作不可修改 `shopId`。`shopId` 建立後視為不可變，目前由應用層禁止 UPDATE。

### 權限與時區

`osr_pyuser` 只有：

```sql
SELECT, INSERT, UPDATE, DELETE ON osr_DB.*
```

沒有 `CREATE / ALTER / DROP`；schema 由 MySQL 管理員建立。

`osr_DB` 的 `DATETIME` 一律以 UTC 儲存。每個 osr 連線都要執行：

```sql
SET SESSION time_zone = '+00:00';
```

這個設定只影響該條連線，不會修改 MySQL 全域 `time_zone`。同一實例的 `Ledger1_DB` / `Ledger13_DB` 依賴 `Asia/Taipei (+08:00)`，因此**不要**執行 `SET GLOBAL time_zone`、修改 `my.cnf` 的 `default-time-zone` 或更改作業系統時區。詳細說明見 `db/README.md`。

### 驗證

```bash
mysql -u root -p -e "SHOW TABLES FROM osr_DB;"
mysql -u root -p -e "SELECT roleId, roleName FROM osr_DB.pfShopRole ORDER BY id;"
mysql -u osr_pyuser -p -e "SELECT COUNT(*) FROM osr_DB.pfShopRole;"

# app user 不可 DDL（應失敗）
mysql -u osr_pyuser -p osr_DB -e "CREATE TABLE _should_fail (id INT);"
```

## 設定 LINE Webhook

dev server 的對外 HTTPS 由 ngrok 提供（已執行並指向 `localhost:3030`）。查詢目前的公開 URL：

```bash
curl -s http://127.0.0.1:4040/api/tunnels
```

到 LINE Developers Console → Messaging API → Webhook settings：

1. Webhook URL 設為 `https://<ngrok-public-url>/webhook`
2. 按 **Verify**，應回傳成功
3. 開啟 **Use webhook**
4. 用手機加入官方帳號，聊天室會收到 `welcome`
5. 若帳號已是好友（不會再產生 follow 事件），改在聊天室傳送 `test` 或 `ping` 驗證

> ngrok 的公開 URL 若變動，需同步更新 LINE Console 的 Webhook URL。

## 平台管理後台（`/admin`）

瀏覽器直接開啟 `http://127.0.0.1:3030/admin`（或 ngrok 公開網址 `/admin`）即可使用，不需要另外起前端服務。

- 預設帳號 `platManager`，密碼 `platManager`；登入後請立即到「變更密碼」修改。
- 頁面：儀表板（店家/員工/角色統計、待指派店長提示）、店家（建立、軟刪除、單店店長指派/更換/移除）、員工查詢、角色權限矩陣、變更密碼。
- 所有頁面由 Jinja2 在伺服器端渲染；表單送出後以 `303` 轉回列表頁（PRG），避免重新整理重送。
- 登入狀態使用既有的 Redis session（`platform_user`），瀏覽器只持有 HttpOnly cookie；每個變更表單都帶 CSRF token，與 session 內的值比對。
- 未登入時一律導向 `/admin/login`；DB 無法連線時回 `503` 說明頁。
- 時間以台北時間（UTC+8）顯示，DB 仍以 UTC 儲存。

`/admin` 與 `/api/platform/*` 共用同一組 service（`app/services/platform_service.py`），JSON API 保留給未來的 LIFF 或其他前端使用。

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/webhook` | 接收 LINE 事件；簽章錯誤回 `403` |
| GET | `/healthz` | 檢查 app 與 Redis |
| GET | `/` | 狀態頁，第一次造訪會建立 Redis session |
| GET | `/api/owner/invites/pending` | 店長待審清單（`submitted`） |
| GET | `/api/owner/invites/codes` | 店長已建立、尚未使用的邀請碼 |
| POST | `/api/owner/invites` | 建立邀請碼；body `{"shopId": "...", "roleId": "..."}` |
| POST | `/api/owner/invites/{id}/approve` | 核准；body `{"roleId": "..."}`（可與建立時不同） |
| POST | `/api/owner/invites/{id}/reject` | 拒絕；body `{"reason": "..."}`（選填） |
| POST | `/api/platform/auth/login` | 平台管理員登入；body `{"userId": "...", "password": "..."}` |
| POST | `/api/platform/auth/logout` | 平台登出 |
| GET | `/api/platform/auth/me` | 目前登入的平台管理員 |
| POST | `/api/platform/auth/change-password` | 修改密碼；body `{"oldPassword": "...", "newPassword": "..."}` |
| POST | `/api/platform/shops` | 建立空店家；body `contact1` 必填 |
| GET | `/api/platform/shops` | 列出店家；`?includeDeleted=true` 含已刪除 |
| GET | `/api/platform/shops/{shopId}` | 單一店家 |
| DELETE | `/api/platform/shops/{shopId}` | 軟刪除店家 |
| POST | `/api/platform/shops/{shopId}/manager` | 指派店長；body `{"lineId": "...", "roleId": "manager"}` |
| PUT | `/api/platform/shops/{shopId}/manager` | 更換店長（停用既有 manager） |
| DELETE | `/api/platform/shops/{shopId}/manager?lineId=...` | 移除指定店長 |
| GET | `/api/platform/staff` | 員工查詢；`shopId` / `roleId` / `keyword` / `activeOnly` |
| GET | `/api/platform/roles` | 角色清單 |
| GET | `/api/platform/roles/auth` | `pfRoleAuth` 清單 |
| POST | `/api/platform/roles/auth` | 設定權限；body `{"roleId": "...", "programName": "...", "isExecute": 0|1}` |

店長 API 一律需要 LIFF access token：

```http
Authorization: Bearer <LIFF access token>
```

後端會以該 token 呼叫 `GET https://api.line.me/v2/profile` 取得 `userId`，再檢查該 lineId 是否為目標店家的 `manager`；非 manager 回 `403`。前端需另外建立 LIFF app 取得 access token（LIFF ID 不寫在後端設定）。

Webhook 流程：驗證 `X-Line-Signature` → 以 `webhookEventId` 去重 → 依事件類型分派：

- `follow`：抓取 profile、寫入 Redis、建立 `shopUserInfo`（guest）、依角色綁定 Rich Menu、回覆 `WELCOME_MESSAGE`
- `unfollow`：將 `follow_status` 改為 `inactive`
- `message`：處理 `test` / `ping`，回覆目前時間與 `WELCOME_MESSAGE`；若正在邀請碼對話中，則優先處理邀請碼輸入
- `postback`：處理 Rich Menu 點擊；`osr:rm:invite_code` 啟動邀請碼對話、`osr:rm:scan_qr` 回覆尚未開放，其餘尚未實作的項目回覆該選單文字

回覆與 profile 查詢等動作都在背景執行，Webhook 會快速回 `200`。

### 邀請碼流程（Phase 3）

`shopGuestInvite.state` 狀態機：

```text
awaiting_guest --(guest 輸入邀請碼並提交資料)--> submitted
submitted      --(店長 approve)---------------> approved
submitted      --(店長 reject)----------------> rejected
```

員工端（LINE）：

1. 點 guest Rich Menu 的「輸入邀請碼」。
2. 依序輸入邀請碼 → 暱稱（可「跳過」）→ 一句自我介紹（可「跳過」）；輸入「取消」可離開。
3. 送出後回覆「已送出，等待店長確認」。Phase 3 不主動 push 通知店長。

店長端（Web）：

1. `POST /api/owner/invites` 建立邀請碼，先指定 `roleId`（顯示於審核畫面）。
2. `GET /api/owner/invites/pending` 取得待審清單。
3. `POST /api/owner/invites/{id}/approve` 核准，可改選最終 `roleId`。
4. 核准時會建立/更新 `userShop`；`shopUserInfo.defaultShop/defaultRole` 只在兩者皆為 NULL 時填入（規則 8b）；`nickName` 只在原本為 NULL 時填入，不覆寫既有值。

`scan_qr`（掃描 QRcode）屬 Phase 3B，尚未開放。

### 測試指令

在 LINE 聊天室傳送 `test` 或 `ping`（大小寫不拘），機器人會回覆目前伺服器時間與 `welcome`：

```text
2026-12-08 11:05:23 (+08:00)
welcome
```

這個指令不需要重新加入好友，適合快速確認 Webhook、Redis 與 Reply API 是否正常。其他訊息目前不會回覆。

### 測試多店切換（平台管理未開發時的繞過方式）

目前**無平台管理程式**，無法在 Web 建店或指派店長；可用以下方式測試：

1. **建立測試店並指派現有 guest 為 manager**
   ```bash
   .venv/bin/python scripts/list_guests.py
   .venv/bin/python scripts/onboard_new_shop.py \
     --owner-line-uid Uxxxx... \
     --shop-id shop001 \
     --shop-name "測試店" \
     --contact1 "測試聯絡人" \
     --dry-run
   .venv/bin/python scripts/onboard_new_shop.py \
     --owner-line-uid Uxxxx... \
     --shop-id shop001 \
     --shop-name "測試店" \
     --contact1 "測試聯絡人"
   ```
   執行後，該用戶下次互動（`test`/`ping`/任何已統一 ensure 的入口）會綁定 manager Rich Menu（需先設定 `RICH_MENU_ID_MANAGER` 並重建 Rich Menu）。

2. **重建 Rich Menu（含「切換店家」）**
   ```bash
   .venv/bin/python scripts/rich_menu.py images
   .venv/bin/python scripts/rich_menu.py create
   ```

3. **產生邀請碼（暫時用 SQL 插入）**
   ```sql
   INSERT INTO shopGuestInvite (shopId, inviterLineId, inviteCode, expiredAt, requestedRoleId, state)
   VALUES ('shop001', 'Uxxxx...', 'TESTCODE8', UTC_TIMESTAMP() + INTERVAL 7 DAY, 'FOH', 'awaiting_guest');
   ```
   然後用 guest 帳號在 LINE 輸入邀請碼完成加入流程。

4. **測試切換店家**
   - 讓同一 `lineId` 在 `userShop` 中有多筆不同 `shopId` 的記錄（重複步驟 1 為另一間店，或用 SQL 插入）
   - 在 LINE 點擊「切換店家」→ 出現 Quick Reply 清單 → 選擇目標店家 → 確認切換成功、Rich Menu 依新角色更新

**注意**：`RICH_MENU_ID_MANAGER` 等需已設定，且重建 Rich Menu 會使既有 per-user 綁定失效，使用者需再次互動以重新綁定。

---

## 平台管理員預設帳號 / 首次登入修改密碼流程

執行 `./scripts/init_db.sh` 時會自動建立預設平台管理員：

| 欄位 | 值 |
|---|---|
| `userId` | `platManager` |
| `userName` | `Platform Manager` |
| 密碼 | `platManager`（預設，`init_db.sh` 以 Argon2id 雜湊後寫入） |
| `userLevel` | `100` |
| `isActive` | `1` |

> ⚠️ **首次登入後請立即修改密碼**：
> 1. 瀏覽器開啟 `/admin` 或呼叫 `POST /api/platform/auth/login`
> 2. 使用 `platManager` / `platManager` 登入
> 3. 進入「變更密碼」（`/admin/password` 或 `POST /api/platform/auth/change-password`）
> 4. 輸入舊密碼、新密碼（至少 8 碼，建議 16+ 碼）、確認新密碼
> 5. 送出完成

**忘記密碼時的重設方式**：
```bash
# 產生隨機安全密碼（24 碼，只印一次）
PYTHONPATH=. .venv/bin/python scripts/set_platform_password.py --user platManager

# 或自行指定密碼
PYTHONPATH=. .venv/bin/python scripts/set_platform_password.py --user platManager --password 'your-new-password'
```
此腳本為 break-glass 路徑，直接更新 `pfUserInfo.userPasswd`，不需舊密碼。

---

## API 端點總表 (含 Request/Response 範例)

### 認證

**登入**
```bash
curl -X POST http://127.0.0.1:3030/api/platform/auth/login \
  -H "Content-Type: application/json" \
  -d '{"userId": "platManager", "password": "platManager"}'
```
```json
{
  "user": {
    "id": 1,
    "userId": "platManager",
    "userName": "Platform Manager",
    "userLevel": 100
  }
}
```

**登出**
```bash
curl -X POST http://127.0.0.1:3030/api/platform/auth/logout
```
```json
{"ok": true}
```

**取得目前用戶**
```bash
curl -X GET http://127.0.0.1:3030/api/platform/auth/me
```
```json
{
  "user": {
    "id": 1,
    "userId": "platManager",
    "userName": "Platform Manager",
    "userLevel": 100
  }
}
```

**變更密碼**
```bash
curl -X POST http://127.0.0.1:3030/api/platform/auth/change-password \
  -H "Content-Type: application/json" \
  -d '{"oldPassword": "platManager", "newPassword": "newSecurePass123"}'
```
```json
{"ok": true}
```

### 店家管理

**建立店家**
```bash
curl -X POST http://127.0.0.1:3030/api/platform/shops \
  -H "Content-Type: application/json" \
  -d '{"contact1": "測試聯絡人", "shopName": "測試店", "bossName": "王老闆", "bossTel": "0912345678"}'
```
```json
{
  "shopId": "shopsev284q22v8eru2p4zgu9u5wi3pg",
  "shopName": "測試店",
  "contact1": "測試聯絡人",
  "bossName": "王老闆",
  "bossTel": "0912345678",
  "contact2": null,
  "isActive": 1,
  "createdAt": "2026-12-11T08:18:40.544425"
}
```

**列出店家**
```bash
curl "http://127.0.0.1:3030/api/platform/shops?includeDeleted=false&limit=100&offset=0"
```
```json
{
  "shops": [
    {
      "shopId": "shopsev284q22v8eru2p4zgu9u5wi3pg",
      "shopName": "測試店",
      "bossName": "王老闆",
      "bossTel": "0912345678",
      "contact1": "測試聯絡人",
      "contact2": null,
      "isActive": 1,
      "deletedAt": null,
      "createdAt": "2026-12-11T08:18:41",
      "updatedAt": "2026-12-11T08:18:41",
      "infoShopName": "測試店",
      "tel": null,
      "addr": null
    }
  ]
}
```

**查詢單一店家**
```bash
curl "http://127.0.0.1:3030/api/platform/shops/shopsev284q22v8eru2p4zgu9u5wi3pg"
```

**軟刪除店家**
```bash
curl -X DELETE "http://127.0.0.1:3030/api/platform/shops/shopsev284q22v8eru2p4zgu9u5wi3pg"
```
```json
{
  "shopId": "shopsev284q22v8eru2p4zgu9u5wi3pg",
  "isActive": 0,
  "deletedAt": "2026-12-11T08:19:32.455099"
}
```

**指派店長**
```bash
curl -X POST "http://127.0.0.1:3030/api/platform/shops/shopsev284q22v8eru2p4zgu9u5wi3pg/manager" \
  -H "Content-Type: application/json" \
  -d '{"lineId": "Utest123", "roleId": "manager"}'
```
```json
{
  "shopId": "shopsev284q22v8eru2p4zgu9u5wi3pg",
  "lineId": "Utest123",
  "roleId": "manager"
}
```

**更換店長**
```bash
curl -X PUT "http://127.0.0.1:3030/api/platform/shops/shopsev284q22v8eru2p4zgu9u5wi3pg/manager" \
  -H "Content-Type: application/json" \
  -d '{"lineId": "Unew456", "roleId": "manager"}'
```

**移除店長**
```bash
curl -X DELETE "http://127.0.0.1:3030/api/platform/shops/shopsev284q22v8eru2p4zgu9u5wi3pg/manager?lineId=Utest123"
```

### 員工查詢
```bash
curl "http://127.0.0.1:3030/api/platform/staff?shopId=shopsev284q22v8eru2p4zgu9u5wi3pg&roleId=manager&keyword=test&activeOnly=true&limit=100&offset=0"
```

**查詢參數**：

| 參數 | 型別 | 說明 |
|------|------|------|
| `shopId` | string | 店家 ID（可選） |
| `roleId` | string | 角色 ID（可選） |
| `keyword` | string | 關鍵字搜尋 LINE userId / 顯示名稱 / 暱稱（可選） |
| `activeOnly` | boolean | 僅顯示啟用帳號（預設 true） |
| `guestOnly` | boolean | **只顯示訪客**（roleId='guest' 或 defaultRole='guest'，含未加入店家者） |
| `includeGuests` | boolean | **包含未加入店家的訪客**（預設 false） |
| `limit` | int | 每頁筆數（預設 100，最大 500） |
| `offset` | int | 偏移量（預設 0） |

> **guestOnly** 與 **includeGuests** 互斥：guestOnly=true 時只看訪客；includeGuests=true 時包含未加入店家的訪客；兩者都 false（預設）時只看有 userShop 記錄的員工。

```json
{
  "staff": [
    {
      "shopUserId": 16,
      "lineId": "Utest123",
      "lineDispName": null,
      "nickName": null,
      "phone": null,
      "email": null,
      "defaultShop": null,
      "defaultRole": "guest",
      "lastLoginAt": null,
      "userActive": 1,
      "shopId": "shopsev284q22v8eru2p4zgu9u5wi3pg",
      "roleId": "manager",
      "linkActive": 1,
      "shopName": "測試店"
    }
  ]
}
```

**狀態顯示邏輯**（Admin UI `/admin/staff`）：

| 使用者類型 | 判斷依據 | 顯示 |
|------------|----------|------|
| 帳號本身停用 | `userActive=0` | **帳號停用**（紅標，最高優先級） |
| 有店家 | `linkActive` (userShop.isActive) | 啟用/停用（綠/紅標） |
| Guest、無店家 | `userActive=1` | **啟用**（綠標） |

### 角色權限

**角色清單**
```bash
curl "http://127.0.0.1:3030/api/platform/roles"
```
```json
{
  "roles": [
    {"roleId": "manager", "roleName": "店長", "description": "店家最高權限...", "isActive": 1},
    {"roleId": "FOH", "roleName": "外場人員", "description": "front-of-house...", "isActive": 1},
    {"roleId": "cashier", "roleName": "收銀員", "description": "櫃檯收銀", "isActive": 1},
    {"roleId": "host", "roleName": "帶位員", "description": "帶位", "isActive": 1},
    {"roleId": "guest", "roleName": "訪客", "description": "尚未加入店家...", "isActive": 1}
  ]
}
```

**權限矩陣**
```bash
curl "http://127.0.0.1:3030/api/platform/roles/auth"
```
```json
{
  "roleAuth": [
    {"roleId": "manager", "programName": "shop_manage", "isExecute": 1, "roleName": "店長"},
    {"roleId": "manager", "programName": "view_biz", "isExecute": 1, "roleName": "店長"},
    {"roleId": "cashier", "programName": "checkout_order", "isExecute": 1, "roleName": "收銀員"}
    // ...
  ]
}
```

**設定權限**
```bash
curl -X POST "http://127.0.0.1:3030/api/platform/roles/auth" \
  -H "Content-Type: application/json" \
  -d '{"roleId": "cashier", "programName": "edit_order", "isExecute": 1}'
```
```json
{"roleId": "cashier", "programName": "edit_order", "isExecute": 1}
```

---

## shopId 格式說明

`shopId` 由系統自動產生，**不可自訂、不可修改**：

| 組成 | 說明 |
|---|---|
| 前綴 | `shop` |
| 主體 | 28 字元（base62 編碼的 UUID 片段，不含 `0` `O` `1` `I` `l`） |
| 總長度 | **32 字元** |

**範例**：`shopsev284q22v8eru2p4zgu9u5wi3pg`

產生邏輯：`platform_service.create_shop()` 內以 `uuid.uuid4().bytes` 取 16 bytes，轉 base62（排除易混淆字元）取前 28 碼，前綴 `shop`。

> ⚠️ `shopId` 是所有店家層資料的主鍵（`pfShopControl`、`shopInfo`、`userShop`、`shopGuestInvite`），一旦建立即視為不可變。應用層的 Update DTO 皆不暴露 `shopId` 欄位。

---

## pfRoleAuth 程式代碼對照表

| programName | 中文說明 | 預設擁有角色 | 備註 |
|---|---|---|---|
| `shop_manage` | 店家管理程式 | manager | 建立/編輯店家、指派店長 |
| `view_biz` | 看營業資訊 | manager | 營收、訂單統計 |
| `create_product` | 建立商品清單 | manager | 商品 CRUD |
| `create_invite` | 建立邀請碼 | manager | 產生/管理邀請碼 |
| `calc_order` | 計算 order | manager, FOH, cashier, host | 算價、加項 |
| `checkout_order` | 結帳 order | manager, FOH, cashier | 刷卡、現金、掃碼 |
| `photo_order` | 拍照 order | manager, FOH, host | 訂單拍照存證 |
| `edit_order` | 修改 order | manager, FOH, host | 改品項、改數量、取消 |

> 權限存於 `pfRoleAuth`（`roleId` + `programName` → `isExecute`）。一個帳號在單一店家只會有一個角色；權限由角色決定，**不會累加**（例如同時是 manager 和 cashier 不可能）。修改權限請用 `/admin/roles` 頁面或 `POST /api/platform/roles/auth`。

---

## 審計日誌 (`pfAuditLog`)

平台所有關鍵操作都會自動記錄至 `pfAuditLog`，支援事後追蹤與合規查核。

### 記錄的操作類型

| Action | 說明 | 記錄內容 |
|--------|------|----------|
| `create` | 建立平台帳號、店家 | 新值完整內容 |
| `update` | 更新帳號資料、權限 | 舊值 + 新值（僅變更欄位） |
| `deactivate` | 停用帳號、店家 | `{isActive: 1}` → `{isActive: 0}` |
| `activate` | 啟用帳號 | `{isActive: 0}` → `{isActive: 1}` |
| `password_reset` | 管理員重設密碼 | `{password_reset: true}`（不記密碼） |
| `password_change` | 自我變更密碼 | `{password_changed: true}`（不記密碼） |
| `login` | 登入成功 | IP、User-Agent |
| `logout` | 登出 | - |
| `assign_manager` | 指派店長 | 店家ID、LINE ID、角色 |
| `remove_manager` | 移除店長 | 店家ID、LINE ID |
| `change_manager` | 更換店長 | 店家ID、新LINE ID、角色 |
| `set_role_auth` | 設定角色權限 | roleId、programName、isExecute |

### 審計日誌查詢 API

```
GET /api/platform/audit
```

**查詢參數**：

| 參數 | 型別 | 說明 |
|------|------|------|
| `actor_user_id` | string | 操作者 userId |
| `target_type` | string | 目標類型 (`platform_account`, `shop`, `shop_manager`, `role_auth`) |
| `target_id` | string | 目標 ID |
| `action` | string | 動作類型 |
| `start_date` | string | 開始日期 (YYYY-MM-DD) |
| `end_date` | string | 結束日期 (YYYY-MM-DD) |
| `limit` | int | 每頁筆數 (預設 100，最大 500) |
| `offset` | int | 偏移量 (預設 0) |

**回應範例**：

```json
{
  "audits": [
    {
      "id": 1,
      "actorUserId": "platManager",
      "actorUserName": "Platform Manager",
      "actorUserLevel": 100,
      "actorIp": "127.0.0.1",
      "actorUserAgent": "Mozilla/5.0...",
      "targetType": "platform_account",
      "targetId": "newuser2",
      "targetName": "New User 2",
      "action": "create",
      "oldValues": null,
      "newValues": {"userId": "newuser2", "userName": "New User 2", "userLevel": 25},
      "requestId": "req-123",
      "createdAt": "2026-12-11 13:24:00"
    }
  ],
  "total": 42
}
```

### 匯出 CSV

```
GET /admin/audit/export
```

支援相同篩選參數，回傳 CSV 檔案，適合離線分析或合規歸檔。

### Admin UI 頁面

瀏覽器開啟 `/admin/audit`，提供：
- 多維度篩選（操作者、目標類型、動作、日期範圍）
- 分頁瀏覽
- 點擊「詳情」按鈕查看完整 JSON（oldValues/newValues 語法高亮）
- 一鍵匯出當前篩選結果為 CSV

### 管理員專用端點

> 僅 `userLevel >= 90` (超管) 可存取 `/admin/audit` 與 `/api/platform/audit*`

### 保留策略與自動清理

審計日誌採用 **三層保留架構**，平衡查詢效能、合規需求與儲存成本：

| 層級 | 保留期限 | 儲存位置 | 特點 |
|------|----------|----------|------|
| **Hot (熱)** | 0 ~ 3 個月 | `pfAuditLog` (主表) | 高頻查詢、即時寫入 |
| **Warm (溫)** | 3 個月 ~ 2 年 | `pfAuditLog_YYYYMM` (月度分表) | 低頻查詢、唯讀 |
| **Cold (冷)** | 2 年 ~ 7 年 | `pfAuditLog_archive_YYYYMM` (歸檔表) | 合規保留、極低頻查詢 |
| **刪除** | > 7 年 | - | 直接 `DROP TABLE`，瞬間完成 |

**自動化排程**：`scripts/audit_rotation.sh` 每月 1 號 02:00 執行（建議加入 crontab）：

```bash
# 1. 建立新月份分表
CREATE TABLE IF NOT EXISTS pfAuditLog_YYYYMM LIKE pfAuditLog;

# 2. 歸檔 2 年前資料（MOVE，非壓縮，保持可查詢）
INSERT INTO pfAuditLog_archive_YYYYMM SELECT ... FROM pfAuditLog WHERE createdAt IN [2年前區間];
DELETE FROM pfAuditLog WHERE createdAt IN [2年前區間];

# 3. 永久刪除 7 年前歸檔表
DROP TABLE IF EXISTS pfAuditLog_archive_YYYYMM;

# 4. 更新統計資訊
ANALYZE TABLE pfAuditLog, pfAuditLog_YYYYMM;
```

**告警閾值**：

| 指標 | 警告 | 嚴重 | 處理動作 |
|------|------|------|----------|
| 當月分表大小 | > 500MB | > 1GB | 檢查異常寫入暴增 |
| 總審計筆數 | > 5,000 萬 | > 1 億 | 評估分區策略調整 |
| 清理作業失敗 | 任何失敗 | - | 立即通知運維 |
| 歸檔表總大小 | **> 3GB** | **> 10GB** | 規劃冷存儲遷移 |

**手動補救操作**（異常情況）：
```bash
# 檢查將刪除資料範圍
mysql -e "SELECT COUNT(*), MIN(createdAt), MAX(createdAt) FROM pfAuditLog WHERE createdAt < DATE_SUB(NOW(), INTERVAL 7 YEAR);"

# 可選：備份後再刪
mysqldump -u osr_admin -p osr_DB pfAuditLog --where="createdAt < DATE_SUB(NOW(), INTERVAL 7 YEAR)" > backup.sql
mysql -e "DELETE FROM pfAuditLog WHERE createdAt < DATE_SUB(NOW(), INTERVAL 7 YEAR);"
mysql -e "OPTIMIZE TABLE pfAuditLog;"
```

---

## Redis 資料

## Redis 資料
## Redis 資料

| Key | 型別 | 內容 |
|---|---|---|
| `{prefix}user:{userId}` | Hash | `user_id`、`displayName`、`pictureUrl`、`statusMessage`、`follow_status`、`first_follow_at`、`last_event_at`；profile 欄位只在有值時寫入 |
| `{prefix}event:{webhookEventId}` | String | 去重標記，TTL 10 分鐘 |
| `{prefix}session:{sid}` | String (JSON) | 瀏覽器 session，cookie 名稱 `osr_sid` |
| `{prefix}stat:follows` | Counter | follow 次數；僅在 follow 時建立，無 TTL |
| `{prefix}invite_conv:{userId}` | Hash | 邀請碼對話狀態（`step`、`code`、`nickname` 等）；TTL `INVITE_CONVERSATION_TTL_SECONDS` |

檢查資料：

```bash
redis-cli --scan --pattern 'osr:*'
redis-cli HGETALL osr:user:<userId>
```

## 測試

```bash
.venv/bin/pytest -q
```

測試使用 `fakeredis` 與假的 LINE client，不需要真實憑證，也不會寫入正式 Redis。`pytest` 不需要 MySQL；DB schema 由 `scripts/init_db.sh` 內的 smoke test 與權限檢查驗證。

Rich Menu 相關測試（`tests/test_rich_menu.py`）涵蓋選單定義、area 範圍、URI/postback payload、postback 回覆與 LINE client 呼叫；Pillow 已列在 `requirements-dev.txt`。

本機模擬 follow 事件（需 `.env` 內已有 `LINE_CHANNEL_SECRET`）：

```bash
.venv/bin/python scripts/simulate_follow.py
.venv/bin/python scripts/simulate_follow.py --url http://127.0.0.1:3030/webhook --user-id Utest
```

> 模擬事件會真的呼叫 LINE Reply API；若 access token 無效，log 會出現警告，但 Webhook 仍會回 `200` 並寫入 Redis。

## 安全注意事項

- 只從原始 request body 驗證簽章，不要重新序列化 JSON。
- 不在 log 中輸出 channel secret、access token 或 reply token。
- Redis 僅綁定 `127.0.0.1`；若未來開放外部連線，請設定 `requirepass` 並填入 `REDIS_PASSWORD`。
- `osr_pyuser` 只給 `SELECT / INSERT / UPDATE / DELETE`，不給 DDL；schema 由 MySQL 管理員或未來的 migration 帳號處理。
- `db/01_create_user.sql` 是密碼模板，`scripts/init_db.sh` 執行時才代入；不要提交真實密碼。
- 不要修改 MySQL 全域 `time_zone` 或 `my.cnf` 的 `default-time-zone`，以免影響同一實例的 `Ledger1_DB` / `Ledger13_DB`。
- `shopId` 建立後視為不可變；應用層的 update DTO 不可暴露 `shopId`。
- 服務目前以 `scripts/dev.sh` 背景執行；之後可改用 pm2 管理。
