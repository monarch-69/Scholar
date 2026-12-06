#!/usr/bin/env bash
# Development server: reloads when code changes.
set -e
cd "$(dirname "$0")"
echo "Starting the local Python environment..."
source ./.venv/bin/activate
echo 'Starting the uvicorn server (development, auto-reload)'
uvicorn app:app --reload
