"""
Sara Express LLC - Native Desktop Application Entry Point
Robust desktop launcher with in-process server thread and graceful shutdown.
"""

import sys
import os
import time
import socket
import threading
import urllib.request
import webview
import uvicorn

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(BASE_DIR, "static", "app_icon.ico")
PORT = 8000
SERVER_URL = f"http://127.0.0.1:{PORT}"

def is_port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('127.0.0.1', port)) == 0

def start_server_in_thread():
    from app import app
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=PORT,
        log_level="error",
        access_log=False
    )
    server = uvicorn.Server(config)
    server.run()

def is_server_ready():
    try:
        req = urllib.request.Request(f"{SERVER_URL}/login")
        with urllib.request.urlopen(req, timeout=1) as resp:
            return resp.status in (200, 303)
    except Exception:
        return False

def main():
    if not is_port_in_use(PORT):
        # Start server in a background thread directly inside this process
        t = threading.Thread(target=start_server_in_thread, daemon=True)
        t.start()
        
        # Wait until server is listening and answering requests
        for _ in range(40):
            if is_server_ready():
                break
            time.sleep(0.2)

    # Launch desktop window
    try:
        window = webview.create_window(
            title="Sara Express LLC - Driver Settlement Software",
            url=f"{SERVER_URL}/login",
            width=1280,
            height=860,
            min_size=(1024, 700),
            confirm_close=False
        )
        webview.start(icon=ICON_PATH if os.path.exists(ICON_PATH) else None, debug=False)
    except Exception as e:
        import webbrowser
        print(f"Opening in default browser: {SERVER_URL}/login")
        webbrowser.open(f"{SERVER_URL}/login")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass

if __name__ == "__main__":
    main()
