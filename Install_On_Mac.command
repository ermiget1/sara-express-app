#!/bin/bash
# M-SELL LOGISTICS LLC - Driver Settlement Software
# Setup and Desktop Shortcut Installer for macOS (MacBook)

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "============================================================"
echo "  M-SELL LOGISTICS LLC - DRIVER SETTLEMENT SOFTWARE"
echo "  MacBook (macOS) Setup & Desktop Installer"
echo "  Denver, CO 80239"
echo "============================================================"
echo ""

# 1. Verify Python 3
echo "[1/4] Checking Python 3..."
if ! command -v python3 &> /dev/null; then
    echo "ERROR: Python 3 was not detected on this MacBook."
    echo "Please download Python 3 from https://www.python.org/downloads/mac-osx/"
    echo "or open Terminal and run: xcode-select --install"
    echo ""
    read -p "Press Enter to exit..."
    exit 1
fi
python3 --version

# 2. Grant executable permissions to Mac scripts
echo "[2/4] Setting execution permissions..."
chmod +x "$DIR/Launch_On_Mac.command"
chmod +x "$DIR/Install_On_Mac.command"

# 3. Create Virtual Environment & Install Dependencies
echo "[3/4] Installing application software dependencies..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi
./venv/bin/pip install --upgrade pip --quiet
./venv/bin/pip install -r requirements.txt --quiet

# Initialize and seed database if seed script exists
if [ -f "seed_1099_data.py" ]; then
    ./venv/bin/python seed_1099_data.py
fi

# 4. Create Desktop Shortcut on MacBook Desktop
echo "[4/4] Creating Desktop shortcut on your MacBook..."
DESKTOP_DIR="$HOME/Desktop"
SHORTCUT_PATH="$DESKTOP_DIR/M-SELL LOGISTICS LLC Settlements.command"

cat << 'EOF' > "$SHORTCUT_PATH"
#!/bin/bash
TARGET_DIR="REPLACE_DIR"
cd "$TARGET_DIR"
./Launch_On_Mac.command
EOF

# Replace target directory with actual directory
sed -i '' "s|REPLACE_DIR|$DIR|g" "$SHORTCUT_PATH" 2>/dev/null || sed -i "s|REPLACE_DIR|$DIR|g" "$SHORTCUT_PATH"
chmod +x "$SHORTCUT_PATH"

echo ""
echo "============================================================"
echo "  INSTALLATION COMPLETED SUCCESSFULLY ON MACBOOK!"
echo "============================================================"
echo ""
echo "A shortcut named 'M-SELL LOGISTICS LLC Settlements.command'"
echo "has been placed on your MacBook Desktop."
echo ""
echo "Default Sign-In Credentials:"
echo "  Username: admin"
echo "  Password: Admin@MSell2026"
echo ""
echo "Starting application now..."
open "http://127.0.0.1:8000" &
./Launch_On_Mac.command
