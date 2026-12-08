# AGENTS.md

## 專案狀態

- Python 3.12 + FastAPI async 後端，作為 LINE Messaging API Webhook 接收端，預設監聽 `0.0.0.0:3030`。
- Redis 用於使用者資料、Webhook 去重、follow 次數統計與瀏覽器 session；dev server 為 `127.0.0.1:6379`、無密碼。
- 設定一律從 `.env` 讀取（`app/config.py`，pydantic-settings）。`.env` 不進 git；修改 `.env.example` 時請同步更新 `Readme.md`。
- 對外 HTTPS 由 ngrok 提供，隧道指向 `localhost:3030`。
- 已處理的 Webhook 事件：`follow`、`unfollow`、`message`；`message` 僅回應 `test` / `ping`，其他文字忽略。

## 常用指令（皆已驗證）

```bash
# 建立環境
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# 測試
.venv/bin/pytest -q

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
```

## 慣例

- 所有 Redis key 都必須加上 `REDIS_PREFIX`，不可直接使用裸 key。
- LINE Webhook 必須使用原始 request body 驗證 `X-Line-Signature`，不可先重新序列化 JSON。
- 不要記錄 channel secret、access token 或 reply token。
- 新增事件處理請放在 `app/line/handlers.py`；Webhook 路由只負責驗簽、去重與分派。
- profile 查詢、回覆訊息等背景工作使用 `BackgroundTasks`，避免阻塞 Webhook 回應；這類工作屬於 best-effort，遺失時可重送事件。
- 測試指令 `test` / `ping` 由 `handle_message()` 處理，會更新 Redis 使用者資料並回覆目前時間與 `WELCOME_MESSAGE`。
- 依賴版本固定在 `requirements.txt` 與 `requirements-dev.txt`，新增依賴後請同步更新。
- 目前未設定 lint / typecheck 指令；不要宣稱專案有這些工具。
