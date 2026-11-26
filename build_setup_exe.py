import os
import sys
import shutil
import PyInstaller.__main__

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def build_setup():
    icon_path = os.path.join(BASE_DIR, "static", "app_icon.ico")
    payload_zip = os.path.join(BASE_DIR, "app_payload.zip")
    
    if not os.path.exists(payload_zip):
        raise FileNotFoundError(f"Missing {payload_zip}")

    args = [
        os.path.join(BASE_DIR, "installer_gui.py"),
        "--name=Setup",
        "--onefile",
        "--noconsole",
        f"--icon={icon_path}",
        f"--add-data={payload_zip};.",
        f"--add-data={icon_path};static",
        "--hidden-import=PIL",
        "--hidden-import=PIL.Image",
        "--hidden-import=PIL.ImageTk",
        "--hidden-import=tkinter",
        "--hidden-import=tkinter.ttk",
        "--clean",
        "-y"
    ]

    print("Building Setup.exe with PyInstaller...")
    PyInstaller.__main__.run(args)
    
    setup_out = os.path.join(BASE_DIR, "dist", "Setup.exe")
    desktop = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Desktop")
    desktop_setup = os.path.join(desktop, "Setup.exe")
    
    if os.path.exists(setup_out):
        shutil.copy2(setup_out, desktop_setup)
        print(f"Copied Setup.exe to Desktop: {desktop_setup} ({os.path.getsize(desktop_setup):,} bytes)")
    else:
        print("Setup.exe not found in dist/")

if __name__ == "__main__":
    build_setup()
