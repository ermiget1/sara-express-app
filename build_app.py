import os
import sys
import PyInstaller.__main__

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def build():
    icon_path = os.path.join(BASE_DIR, "static", "app_icon.ico")
    
    args = [
        os.path.join(BASE_DIR, "desktop_app.py"),
        "--name=SARA_EXPRESS_LLC_Settlements",
        "--noconsole",
        "--onedir",
        f"--icon={icon_path}",
        f"--add-data={os.path.join(BASE_DIR, 'templates')};templates",
        f"--add-data={os.path.join(BASE_DIR, 'static')};static",
        f"--add-data={os.path.join(BASE_DIR, 'settlements.db')};.",
        f"--add-data={os.path.join(BASE_DIR, 'SARA_EXPRESS_LLC_1099_Settlements_2026.xlsx')};.",
        f"--add-data={os.path.join(BASE_DIR, 'logo.png')};.",
        "--hidden-import=uvicorn.logging",
        "--hidden-import=uvicorn.loops",
        "--hidden-import=uvicorn.loops.auto",
        "--hidden-import=uvicorn.protocols",
        "--hidden-import=uvicorn.protocols.http",
        "--hidden-import=uvicorn.protocols.http.auto",
        "--hidden-import=uvicorn.lifespan",
        "--hidden-import=uvicorn.lifespan.on",
        "--hidden-import=openpyxl",
        "--hidden-import=reportlab",
        "--hidden-import=jinja2",
        "--hidden-import=fastapi",
        "--hidden-import=sqlite3",
        "--hidden-import=clr_loader",
        "--hidden-import=webview",
        "--clean",
        "-y"
    ]
    
    print("Starting PyInstaller build...")
    PyInstaller.__main__.run(args)
    print("Build complete.")

if __name__ == "__main__":
    build()
