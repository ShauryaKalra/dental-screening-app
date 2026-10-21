#!/usr/bin/env bash
# Starts the API (port 8000) and the web app (port 5173) together. Ctrl+C stops both.
# The dev server is exposed on your network, so a phone on the same Wi-Fi can open http://<this-computer-ip>:5173.
# The API itself stays on localhost; the dev server proxies /api to it.
set -euo pipefail
cd "$(dirname "$0")"

# The reviewer cookie is Secure by default; local http needs it off. Never set this in production.
export COOKIE_SECURE="${COOKIE_SECURE:-false}"

# --no-access-log: the clinic search passes the user's coordinates in the URL, which must not end up in logs
"${PYTHON:-python3}" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT INT TERM

cd frontend
[ -d node_modules ] || npm install
npm run dev -- --host --port 5173
