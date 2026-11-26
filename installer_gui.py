import os
import sys
import zipfile
import threading
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk

# Base directory resolution
if getattr(sys, 'frozen', False):
    BUNDLE_DIR = sys._MEIPASS
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))

PAYLOAD_ZIP = os.path.join(BUNDLE_DIR, "app_payload.zip")
DEFAULT_INSTALL_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "Programs",
    "SARA_EXPRESS_LLC_Settlements"
)

def make_shortcut(target, shortcut_path, icon=None, description=""):
    try:
        clean_target = os.path.abspath(target).replace("\\", "\\\\")
        clean_dir = os.path.dirname(os.path.abspath(target)).replace("\\", "\\\\")
        clean_lnk = os.path.abspath(shortcut_path).replace("\\", "\\\\")
        
        vbs = f'Set WshShell = CreateObject("WScript.Shell")\n'
        vbs += f'Set Shortcut = WshShell.CreateShortcut("{clean_lnk}")\n'
        vbs += f'Shortcut.TargetPath = "{clean_target}"\n'
        vbs += f'Shortcut.WorkingDirectory = "{clean_dir}"\n'
        if icon and os.path.exists(icon):
            clean_icon = os.path.abspath(icon).replace("\\", "\\\\")
            vbs += f'Shortcut.IconLocation = "{clean_icon},0"\n'
        if description:
            vbs += f'Shortcut.Description = "{description}"\n'
        vbs += 'Shortcut.Save\n'

        temp_vbs = os.path.join(os.environ.get("TEMP", os.path.dirname(shortcut_path)), "_temp_shortcut.vbs")
        with open(temp_vbs, "w", encoding="utf-8") as f:
            f.write(vbs)
        subprocess.run(["wscript.exe", temp_vbs], check=True)
        if os.path.exists(temp_vbs):
            os.remove(temp_vbs)
    except Exception as e:
        print("Shortcut error:", e)

class SetupWizard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Sara Express LLC - Driver Settlement Software Setup")
        self.geometry("560x420")
        self.resizable(False, False)
        self.configure(bg="#F8FAFC")

        # Window icon if available
        icon_path = os.path.join(BUNDLE_DIR, "static", "app_icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        self.install_dir = DEFAULT_INSTALL_DIR
        self.launch_after = tk.BooleanVar(value=True)

        self.create_widgets()

    def create_widgets(self):
        # Header banner
        header = tk.Frame(self, bg="#0B2545", height=80)
        header.pack(fill="x", side="top")

        title_lbl = tk.Label(
            header,
            text="Sara Express LLC",
            font=("Segoe UI", 16, "bold"),
            fg="#FFFFFF",
            bg="#0B2545"
        )
        title_lbl.pack(anchor="w", padx=20, pady=(12, 0))

        sub_lbl = tk.Label(
            header,
            text="Driver Settlement Management • Software Installer",
            font=("Segoe UI", 9),
            fg="#94A3B8",
            bg="#0B2545"
        )
        sub_lbl.pack(anchor="w", padx=20, pady=(0, 10))

        # Main body
        self.body = tk.Frame(self, bg="#F8FAFC", padx=24, pady=20)
        self.body.pack(fill="both", expand=True)

        self.desc_lbl = tk.Label(
            self.body,
            text="This wizard will install the official Sara Express LLC Driver Settlement\n"
                 "Software onto your computer. No command lines or live server required.",
            font=("Segoe UI", 10),
            fg="#1E293B",
            bg="#F8FAFC",
            justify="left"
        )
        self.desc_lbl.pack(anchor="w", pady=(0, 15))

        # Destination frame
        dest_frame = tk.LabelFrame(
            self.body,
            text=" Installation Directory ",
            font=("Segoe UI", 9, "bold"),
            fg="#0B2545",
            bg="#F8FAFC",
            padx=12,
            pady=10
        )
        dest_frame.pack(fill="x", pady=(0, 15))

        self.dir_entry = tk.Entry(dest_frame, font=("Segoe UI", 9), bg="#FFFFFF")
        self.dir_entry.insert(0, self.install_dir)
        self.dir_entry.pack(fill="x")

        # Checkbox
        self.chk = tk.Checkbutton(
            self.body,
            text="Create Desktop Shortcut with Truck Icon",
            font=("Segoe UI", 9),
            fg="#0F172A",
            bg="#F8FAFC",
            variable=tk.BooleanVar(value=True),
            state="disabled"
        )
        self.chk.pack(anchor="w", pady=(0, 5))

        self.chk_launch = tk.Checkbutton(
            self.body,
            text="Launch Sara Express LLC Settlements when installation finishes",
            font=("Segoe UI", 9),
            fg="#0F172A",
            bg="#F8FAFC",
            variable=self.launch_after
        )
        self.chk_launch.pack(anchor="w", pady=(0, 15))

        # Progress bar
        self.progress = ttk.Progressbar(self.body, mode="indeterminate")

        self.status_lbl = tk.Label(
            self.body,
            text="Ready to install.",
            font=("Segoe UI", 8, "italic"),
            fg="#64748B",
            bg="#F8FAFC"
        )
        self.status_lbl.pack(anchor="w")

        # Bottom buttons
        btn_bar = tk.Frame(self, bg="#E2E8F0", height=50, padx=20, pady=10)
        btn_bar.pack(fill="x", side="bottom")

        self.cancel_btn = tk.Button(
            btn_bar,
            text="Cancel",
            font=("Segoe UI", 9),
            command=self.destroy,
            width=10
        )
        self.cancel_btn.pack(side="right", padx=(8, 0))

        self.install_btn = tk.Button(
            btn_bar,
            text="Install Now",
            font=("Segoe UI", 9, "bold"),
            bg="#10B981",
            fg="#FFFFFF",
            command=self.start_installation,
            width=14,
            relief="flat"
        )
        self.install_btn.pack(side="right")

    def start_installation(self):
        self.install_dir = self.dir_entry.get().strip()
        if not self.install_dir:
            messagebox.showerror("Error", "Please enter a valid installation directory.")
            return

        self.install_btn.config(state="disabled")
        self.cancel_btn.config(state="disabled")
        self.dir_entry.config(state="disabled")
        self.progress.pack(fill="x", pady=(5, 5))
        self.progress.start(10)
        self.status_lbl.config(text="Extracting application files and setting up software...")

        thread = threading.Thread(target=self.run_install, daemon=True)
        thread.start()

    def run_install(self):
        try:
            os.makedirs(self.install_dir, exist_ok=True)

            # Unpack zip
            if os.path.exists(PAYLOAD_ZIP):
                with zipfile.ZipFile(PAYLOAD_ZIP, 'r') as zf:
                    zf.extractall(self.install_dir)
            else:
                raise FileNotFoundError(f"Installation payload not found: {PAYLOAD_ZIP}")

            # Create Desktop Shortcut
            exe_path = os.path.join(self.install_dir, "SARA_EXPRESS_LLC_Settlements.exe")
            ico_path = os.path.join(self.install_dir, "static", "app_icon.ico")
            desktop = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Desktop")
            shortcut_desktop = os.path.join(desktop, "Sara Express LLC - Driver Settlements.lnk")
            
            make_shortcut(
                target=exe_path,
                shortcut_path=shortcut_desktop,
                icon=ico_path,
                description="Sara Express LLC - Driver Settlement Software"
            )

            # Create Start Menu Shortcut
            start_menu = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
            if os.path.exists(start_menu):
                shortcut_start = os.path.join(start_menu, "Sara Express LLC - Driver Settlements.lnk")
                make_shortcut(
                    target=exe_path,
                    shortcut_path=shortcut_start,
                    icon=ico_path,
                    description="Sara Express LLC - Driver Settlement Software"
                )

            self.after(0, self.finish_success, exe_path)

        except Exception as e:
            self.after(0, self.finish_error, str(e))

    def finish_success(self, exe_path):
        self.progress.stop()
        self.progress.pack_forget()
        self.status_lbl.config(text="Installation completed successfully!", fg="#065F46", font=("Segoe UI", 9, "bold"))
        self.desc_lbl.config(text="Sara Express LLC Driver Settlement Software is now installed!\n"
                                  "A shortcut has been created on your Desktop with the official logo.", fg="#065F46")
        
        self.install_btn.config(text="Finish", state="normal", bg="#0B2545", command=lambda: self.on_finish(exe_path))

    def on_finish(self, exe_path):
        if self.launch_after.get() and os.path.exists(exe_path):
            try:
                subprocess.Popen([exe_path], cwd=os.path.dirname(exe_path))
            except Exception as e:
                print("Launch error:", e)
        self.destroy()

    def finish_error(self, err_msg):
        self.progress.stop()
        self.progress.pack_forget()
        self.status_lbl.config(text="Installation failed.", fg="#DC2626")
        messagebox.showerror("Installation Error", f"An error occurred during installation:\n{err_msg}")
        self.cancel_btn.config(state="normal")

if __name__ == "__main__":
    app = SetupWizard()
    app.mainloop()
