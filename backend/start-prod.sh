#!/usr/bin/env bash
# Production server.
# Exactly ONE worker: the answer cache, rate limits and the 100-person
# capacity counter live in this process's memory. More workers would each
# keep their own copy and let more people in than intended.
set -e
cd "$(dirname "$0")"
source ./.venv/bin/activate
export SCHOLAR_ENV=production
exec uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1
