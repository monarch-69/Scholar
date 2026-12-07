#!/usr/bin/env bash
# Production server: the API and the built frontend on 127.0.0.1:8000.
#
# Exactly one worker. Rate limits, the 100-person counter and the answer
# cache live in this process's memory; several workers would each keep their
# own copy and let in more people than intended.
#
# Requests are logged by the app itself (with the real visitor IP and user),
# to the terminal and to logs/scholar.log, so uvicorn's own access log is off.
#
# Build the frontend first:  (cd ../frontend && npm ci && npm run build)
# Behind Cloudflare Tunnel, set TRUSTED_PROXY_HEADER=CF-Connecting-IP in .env
# so each visitor is rate-limited by their own IP.
set -euo pipefail
cd "$(dirname "$0")"
source ./.venv/bin/activate
export SCHOLAR_ENV=production
exec uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1 --no-server-header --no-access-log
