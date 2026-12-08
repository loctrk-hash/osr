#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

LOG_DIR="$ROOT_DIR/logs"
PID_FILE="$LOG_DIR/osr.pid"
LOG_FILE="$LOG_DIR/osr.log"
VENV="$ROOT_DIR/.venv"

mkdir -p "$LOG_DIR"

# Read only the keys needed here; do not `source` .env because secrets may
# contain characters that the shell would interpret.
env_value() {
  local key="$1"
  [[ -f "$ROOT_DIR/.env" ]] || return 0
  sed -n "s/^[[:space:]]*${key}[[:space:]]*=[[:space:]]*//p" "$ROOT_DIR/.env" \
    | tail -n 1 \
    | tr -d '\r' \
    | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"
}

HOST="$(env_value APP_HOST)"
PORT="$(env_value APP_PORT)"
LOG_LEVEL="$(env_value LOG_LEVEL)"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-3030}"
LOG_LEVEL="${LOG_LEVEL:-INFO}"

is_running() {
  [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null
}

start() {
  if is_running; then
    echo "already running (pid $(cat "$PID_FILE"))"
    return 0
  fi

  if [[ ! -x "$VENV/bin/uvicorn" ]]; then
    echo "error: $VENV/bin/uvicorn not found; run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
  fi

  nohup "$VENV/bin/uvicorn" app.main:app \
    --host "$HOST" \
    --port "$PORT" \
    --log-level "${LOG_LEVEL,,}" \
    >>"$LOG_FILE" 2>&1 &
  echo $! >"$PID_FILE"

  sleep 1
  if is_running; then
    echo "started (pid $(cat "$PID_FILE")) on $HOST:$PORT"
    echo "log: $LOG_FILE"
  else
    echo "failed to start; recent log output:" >&2
    tail -n 30 "$LOG_FILE" >&2 || true
    rm -f "$PID_FILE"
    exit 1
  fi
}

stop() {
  if ! is_running; then
    echo "not running"
    rm -f "$PID_FILE"
    return 0
  fi

  local pid
  pid="$(cat "$PID_FILE")"
  kill "$pid"

  for _ in {1..20}; do
    if ! kill -0 "$pid" 2>/dev/null; then
      break
    fi
    sleep 0.25
  done

  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid"
  fi

  rm -f "$PID_FILE"
  echo "stopped (pid $pid)"
}

status() {
  if is_running; then
    echo "running (pid $(cat "$PID_FILE")) on $HOST:$PORT"
  else
    echo "not running"
  fi
}

logs() {
  tail -f "$LOG_FILE"
}

case "${1:-start}" in
  start)
    start
    ;;
  stop)
    stop
    ;;
  restart)
    stop
    start
    ;;
  status)
    status
    ;;
  logs)
    logs
    ;;
  *)
    echo "usage: $0 {start|stop|restart|status|logs}" >&2
    exit 1
    ;;
esac
