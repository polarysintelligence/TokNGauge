#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

# Create virtual environment if it doesn't exist
if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi

# Activate virtual environment
source .venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install -q -r requirements.txt

# Start the server. If the port is taken, server.py says so and exits: it
# reuses a running TokNGauge and never kills another program.
echo "Starting TokNGauge on http://localhost:${TOKNGAUGE_PORT:-8770} ..."
exec python server.py
