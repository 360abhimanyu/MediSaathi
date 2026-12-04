#!/usr/bin/env bash
# Start MediSaathi on http://127.0.0.1:8000
cd "$(dirname "$0")"
exec python3 -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}" --reload
