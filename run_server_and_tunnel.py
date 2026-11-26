import os
import sys
import subprocess
import time
import re
import webbrowser
from pathlib import Path

# Fix Windows console encoding
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

BASE_DIR = Path(__file__).resolve().parent

def main():
    print("=====================================================")
    print(" Sara Express LLC - SETTLEMENT SOFTWARE SERVER")
    print(" City, State ZIP")
    print("=====================================================\n")

    # Start FastAPI Uvicorn Server
    python_exe = sys.executable
    print("[1/2] Starting Sara Express LLC Settlement Engine...")
    server_cmd = [
        python_exe, "-m", "uvicorn", "app:app",
        "--host", "0.0.0.0",
        "--port", "8000"
    ]
    server_proc = subprocess.Popen(
        server_cmd,
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True
    )
    time.sleep(2)

    # Start Cloudflare Tunnel for Remote HTTPS
    cloudflared_exe = BASE_DIR / "bin" / "cloudflared.exe"
    tunnel_url = None
    tunnel_proc = None

    if cloudflared_exe.exists():
        print("[2/2] Starting Secure Remote HTTPS Link (Cloudflare)...")
        tunnel_proc = subprocess.Popen(
            [str(cloudflared_exe), "tunnel", "--url", "http://127.0.0.1:8000"],
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True
        )

        # Read tunnel output to extract URL
        start_time = time.time()
        while time.time() - start_time < 15:
            line = tunnel_proc.stdout.readline()
            if not line:
                break
            match = re.search(r"https://[a-zA-Z0-9\-]+\.trycloudflare\.com", line)
            if match:
                tunnel_url = match.group(0)
                break
            time.sleep(0.1)

    print("\n" + "=" * 55)
    print("  Sara Express LLC SERVER IS ONLINE & RUNNING!")
    print("=" * 55)
    print("\n  [LOCAL PC] On This Computer:")
    print("     http://localhost:8000")
    print("\n  [WI-FI] Chromebook / Phone in Office:")
    print("     http://192.168.0.58:8000")

    if tunnel_url:
        print("\n  [REMOTE] Worldwide Access (Anywhere / Any Device):")
        print(f"     {tunnel_url}")
        
        # Save remote link to text file on Desktop
        desktop_dir = Path.home() / "Desktop"
        if desktop_dir.exists():
            (desktop_dir / "SARA_EXPRESS_LLC_Remote_Link.txt").write_text(
                f"Sara Express LLC Remote Link:\n{tunnel_url}\n\nLogin: admin\nPassword: Admin@Sara2026\n",
                encoding="utf-8"
            )

    print("\n" + "=" * 55)
    print("  Press Ctrl+C to stop the server.")
    print("=" * 55 + "\n")

    # Automatically open Chrome or default browser
    target = tunnel_url if tunnel_url else "http://localhost:8000"
    webbrowser.open(target)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping servers...")
        if tunnel_proc:
            tunnel_proc.terminate()
        server_proc.terminate()
        print("Done.")

if __name__ == "__main__":
    main()
