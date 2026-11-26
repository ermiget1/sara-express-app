import os
import sys

# Crucial for pythonw.exe on Windows:
# When launched without a console, sys.stdout and sys.stderr are None.
# uvicorn and logging crash unless stdout and stderr are redirected to a stream or log file.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE_DIR, "server.log")

if sys.stdout is None or sys.stderr is None:
    log_fd = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_fd
    if sys.stderr is None:
        sys.stderr = log_fd

import uvicorn
from app import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")
