#!/bin/bash
# M-SELL LOGISTICS LLC - Driver Settlement Software
# 1-Click Launcher for macOS (MacBook)

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "============================================================"
echo "  M-SELL LOGISTICS LLC - DRIVER SETTLEMENT SOFTWARE"
echo "  MacBook Edition (macOS)"
echo "  Denver, CO 80239"
echo "============================================================"
echo ""

# 1. Verify Python 3
if ! command -v python3 &> /dev/null; then
    echo "ERROR: Python 3 was not detected on this MacBook."
    echo "Please download Python 3 from: https://www.python.org/downloads/mac-osx/"
    echo "or open Terminal and run: xcode-select --install"
    echo ""
    read -p "Press Enter to exit..."
    exit 1
fi

# 2. Setup virtual environment if missing
if [ ! -d "venv" ]; then
    echo "[1/2] Setting up local environment for MacBook (one-time setup)..."
    python3 -m venv venv
    ./venv/bin/pip install --upgrade pip --quiet
    ./venv/bin/pip install -r requirements.txt --quiet
    if [ -f "seed_1099_data.py" ]; then
        ./venv/bin/python seed_1099_data.py
    fi
fi

# 3. Launch Application
echo "[2/2] Launching M-SELL LOGISTICS LLC Settlements..."
echo ""
echo "Application URL: http://127.0.0.1:8000"
echo "Default Login: admin / Admin@MSell2026"
echo ""

# Automatically open in default browser
(sleep 1.5 && open "http://127.0.0.1:8000") &

./venv/bin/python -m uvicorn app:app --host 0.0.0.0 --port 8000
