#!/usr/bin/env bash
# Run on a freshly restored Ubuntu VM after copying/cloning this repository.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$root"
sudo apt-get update
sudo apt-get install -y python3 python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python generate_logs.py
printf '\nThe synthetic fixture and Python environment are ready. Start FastAPI on the VM:\n'
printf '  .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1\n'
