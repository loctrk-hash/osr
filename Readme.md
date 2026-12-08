# OSR LINE Webhook

以 Python async 建立的 LINE Messaging API Webhook 後端。使用者加入官方帳號（follow）後，會收到 `welcome` 訊息；在聊天室傳送 `test` 或 `ping` 可取得目前時間與 `welcome`。使用者資料、Webhook 去重紀錄、follow 次數與瀏覽器 session 都存在 Redis。

## 技術棧

| 元件 | 用途 |
|---|---|
| Python 3.12 + FastAPI + uvicorn | HTTP server（預設 `0.0.0.0:3030`） |
| Redis 7 + `redis.asyncio` | 使用者資料、事件去重、session |
| httpx | 呼叫 LINE Reply / Profile API |
| pydantic-settings | 從 `.env` 讀取設定 |
| pytest + fakeredis | 單元測試，不碰正式 Redis |

## 專案結構

```
app/
├── main.py            # FastAPI app factory、lifespan、狀態頁
├── config.py          # .env 設定
├── deps.py            # FastAPI dependencies
├── redis_client.py    # Redis async client
├── session.py         # Redis-backed session middleware
├── line/
│   ├── security.py    # X-Line-Signature 驗證
│   ├── client.py      # LINE API client
│   └── handlers.py    # follow / unfollow / message 處理
└── routers/
    ├── webhook.py     # POST /webhook
    └── health.py      # GET /healthz
scripts/
├── dev.sh             # 啟動 / 停止 / log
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

## 設定項目（`.env`）

| 變數 | 預設值 | 說明 |
|---|---|---|
| `LINE_CHANNEL_SECRET` | 空 | Messaging API channel secret，用於驗證簽章 |
| `LINE_CHANNEL_ACCESS_TOKEN` | 空 | Long-lived channel access token |
| `LINE_API_BASE_URL` | `https://api.line.me` | LINE API 位址 |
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

`.env` 已被 `.gitignore` 忽略，請勿提交。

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

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/webhook` | 接收 LINE 事件；簽章錯誤回 `403` |
| GET | `/healthz` | 檢查 app 與 Redis |
| GET | `/` | 狀態頁，第一次造訪會建立 Redis session |

Webhook 流程：驗證 `X-Line-Signature` → 以 `webhookEventId` 去重 → 依事件類型分派：

- `follow`：抓取 profile、寫入 Redis、回覆 `WELCOME_MESSAGE`
- `unfollow`：將 `follow_status` 改為 `inactive`
- `message`：僅處理 `test` / `ping`，回覆目前時間與 `WELCOME_MESSAGE`，其他文字忽略

回覆與 profile 查詢等動作都在背景執行，Webhook 會快速回 `200`。

### 測試指令

在 LINE 聊天室傳送 `test` 或 `ping`（大小寫不拘），機器人會回覆目前伺服器時間與 `welcome`：

```text
2026-12-08 11:05:23 (+08:00)
welcome
```

這個指令不需要重新加入好友，適合快速確認 Webhook、Redis 與 Reply API 是否正常。其他訊息目前不會回覆。

## Redis 資料

| Key | 型別 | 內容 |
|---|---|---|
| `{prefix}user:{userId}` | Hash | `user_id`、`displayName`、`pictureUrl`、`statusMessage`、`follow_status`、`first_follow_at`、`last_event_at`；profile 欄位只在有值時寫入 |
| `{prefix}event:{webhookEventId}` | String | 去重標記，TTL 10 分鐘 |
| `{prefix}session:{sid}` | String (JSON) | 瀏覽器 session，cookie 名稱 `osr_sid` |
| `{prefix}stat:follows` | Counter | follow 次數；僅在 follow 時建立，無 TTL |

檢查資料：

```bash
redis-cli --scan --pattern 'osr:*'
redis-cli HGETALL osr:user:<userId>
```

## 測試

```bash
.venv/bin/pytest -q
```

測試使用 `fakeredis` 與假的 LINE client，不需要真實憑證，也不會寫入正式 Redis。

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
- 服務目前以 `scripts/dev.sh` 背景執行；之後可改用 pm2 管理。
