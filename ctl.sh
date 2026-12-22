#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PID_FILE="$ROOT/data/pan.pid"
LOG_FILE="$ROOT/data/console.log"
PORT=8765
HOST="127.0.0.1"

mkdir -p "$ROOT/data"
chmod 700 "$ROOT/data" 2>/dev/null || true

python_bin() {
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    echo "$ROOT/.venv/bin/python"
  else
    echo "python3"
  fi
}

is_our_pid() {
  local pid="$1"
  [[ -n "$pid" && -d "/proc/$pid" ]] || return 1
  local cwd cmd
  cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
  cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
  [[ "$cwd" == "$ROOT" && "$cmd" == *"app.main"* ]]
}

find_pid() {
  local pid=""
  if [[ -f "$PID_FILE" ]]; then
    pid="$(tr -d '[:space:]' < "$PID_FILE" || true)"
    if is_our_pid "$pid"; then
      echo "$pid"
      return 0
    fi
  fi
  local candidate
  for candidate in $(pgrep -f "python3 -m app.main|\\.venv/bin/python -m app.main" || true); do
    if is_our_pid "$candidate"; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

port_pid() {
  ss -ltnp 2>/dev/null | awk -v port=":$PORT" '$4 ~ port { if (match($0, /pid=[0-9]+/)) { print substr($0, RSTART+4, RLENGTH-4); exit } }'
}

http_ok() {
  curl -fsS -o /dev/null --max-time 3 "http://$HOST:$PORT/" 2>/dev/null 
}

rss_kb() {
  local pid="$1"
  awk '/VmRSS:/ { print $2 }' "/proc/$pid/status" 2>/dev/null || echo "-"
}

start() {
  local pid
  if pid="$(find_pid)"; then
    echo "已在运行 pid=$pid"
    status
    return 0
  fi
  local occupied
  occupied="$(port_pid || true)"
  if [[ -n "$occupied" ]]; then
    echo "端口 $PORT 已被其他进程占用 pid=$occupied"
    return 1
  fi
  cd "$ROOT"
  export MALLOC_ARENA_MAX=2
  nohup "$(python_bin)" -m app.main >> "$LOG_FILE" 2>&1 &
  pid=$!
  echo "$pid" > "$PID_FILE"
  local i
  for i in $(seq 1 40); do
    if http_ok; then
      echo "已启动 pid=$pid  http://$HOST:$PORT"
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "启动失败，最近日志："
      tail -n 30 "$LOG_FILE" || true
      rm -f "$PID_FILE"
      return 1
    fi
    sleep 0.25
  done
  echo "进程已拉起，但端口 $PORT 尚未就绪 pid=$pid"
  return 1
}

stop() {
  local pid
  if ! pid="$(find_pid)"; then
    rm -f "$PID_FILE"
    echo "未在运行"
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  local i
  for i in $(seq 1 40); do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$PID_FILE"
      echo "已停止 pid=$pid"
      return 0
    fi
    sleep 0.25
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$PID_FILE"
  echo "已强制停止 pid=$pid"
}

status() {
  local pid
  if ! pid="$(find_pid)"; then
    echo "状态: 未运行"
    echo "端口: $PORT"
    return 1
  fi
  local listen http mem
  if ss -ltn | grep -q ":$PORT "; then
    listen="监听中"
  else
    listen="未监听"
  fi
  if http_ok; then
    http="可访问"
  else
    http="不可访问"
  fi
  mem="$(rss_kb "$pid")"
  echo "状态: 运行中"
  echo "pid: $pid"
  echo "端口: $PORT $listen"
  echo "页面: $http"
  echo "内存: ${mem} KB"
  echo "日志: $LOG_FILE"
  echo "详细日志: $ROOT/data/logs/pan.jsonl"
}

usage() {
  echo "用法: $0 {start|stop|restart|status}"
}

cmd="${1:-}"
case "$cmd" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) status ;;
  *) usage; exit 1 ;;
esac
