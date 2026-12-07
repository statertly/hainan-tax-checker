#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

load_dotenv() {
  local env_file="$1"
  [ -f "$env_file" ] || return 0
  while IFS= read -r raw || [ -n "$raw" ]; do
    local line="${raw#"${raw%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [ -z "$line" ] && continue
    case "$line" in \#*) continue ;; esac
    case "$line" in
      *=*)
        local key="${line%%=*}"
        local val="${line#*=}"
        key="${key%"${key##*[![:space:]]}"}"
        val="${val#"${val%%[![:space:]]*}"}"
        val="${val%\"}"; val="${val#\"}"
        val="${val%\'}"; val="${val#\'}"
        if [ -z "${!key:-}" ]; then
          export "$key=$val"
        fi
        ;;
    esac
  done < "$env_file"
}

find_python() {
  local cand
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then
      if "$cand" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
        echo "$cand"
        return 0
      fi
    fi
  done
  echo "[hainan-tax-checker] 未找到 Python 3.10+，请先安装 Python 3.10 或更高版本。" >&2
  return 1
}

is_port_free() {
  local py_bin="$1" host="$2" port="$3"
  "$py_bin" - "$host" "$port" << 'PY'
import socket, sys
host, port = sys.argv[1], int(sys.argv[2])
s = socket.socket()
try:
    s.bind((host, port))
    sys.exit(0)
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
}

load_dotenv "$ROOT_DIR/.env"

HOST="${HOST:-127.0.0.1}"
export QCC_LIVE="${QCC_LIVE:-0}"
if [ -z "${T003_OFFLINE:-}" ] && [ -z "${T003_LLM_API_KEY:-}" ] && [ ! -f "$ROOT_DIR/.runtime/llm.json" ]; then
  export T003_OFFLINE="1"
fi

VENV_PY="$ROOT_DIR/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  SYS_PY="$(find_python)"
  echo "[hainan-tax-checker] 首次启动：使用 $SYS_PY 创建虚拟环境 .venv ..."
  "$SYS_PY" -m venv "$ROOT_DIR/.venv"
fi

if ! "$VENV_PY" -c "import fastapi, uvicorn, pymupdf, openpyxl, docx, pdfplumber, httpx" 2>/dev/null; then
  echo "[hainan-tax-checker] 正在安装依赖 (requirements.txt) ..."
  "$VENV_PY" -m pip install -r "$ROOT_DIR/requirements.txt"
fi

if [ -z "${PORT:-}" ]; then
  PORT=8000
  while ! is_port_free "$VENV_PY" "$HOST" "$PORT" && [ "$PORT" -lt 8020 ]; do
    PORT=$((PORT + 1))
  done
fi

URL="http://${HOST}:${PORT}/"
HEALTH_URL="http://${HOST}:${PORT}/api/health"
echo "[hainan-tax-checker] 启动工作台：${URL} (T003_OFFLINE=${T003_OFFLINE:-0}, QCC_LIVE=${QCC_LIVE})"
echo "[hainan-tax-checker] 按 Ctrl+C 停止服务。"

if [ "${NO_BROWSER:-0}" != "1" ]; then
  (
    for _ in $(seq 1 40); do
      sleep 0.3
      if "$VENV_PY" -c "import urllib.request; urllib.request.urlopen('$HEALTH_URL', timeout=1)" >/dev/null 2>&1; then
        if command -v open >/dev/null 2>&1; then
          open "$URL" >/dev/null 2>&1 || true
        elif command -v xdg-open >/dev/null 2>&1; then
          xdg-open "$URL" >/dev/null 2>&1 || true
        fi
        break
      fi
    done
  ) &
fi

exec "$VENV_PY" -m uvicorn app.main:app --host "$HOST" --port "$PORT"
