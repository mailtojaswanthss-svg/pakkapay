#!/bin/sh
# Start the API on localhost and the review screen on the public port.
set -e
uvicorn invoiceguard.api:app --host 127.0.0.1 --port 8000 &
exec streamlit run src/invoiceguard/ui.py \
    --server.address 0.0.0.0 --server.port "${PORT:-7860}" \
    --server.headless true --browser.gatherUsageStats false
