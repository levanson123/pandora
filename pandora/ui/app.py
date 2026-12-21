from __future__ import annotations

import threading
import os
import tkinter as tk
from tkinter import ttk
import tkinter.messagebox

from .api import CoreApi
from .pages.annotation import AnnotationPage
from .pages.dashboard import DashboardPage
from .theme import COLORS, FONT_FAMILY


class PandoraControlCenter:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Pandora AI - Control Center")
        ui_width = int(os.environ.get("PANDORA_UI_WIDTH", "1280"))
        ui_height = int(os.environ.get("PANDORA_UI_HEIGHT", "820"))
        ui_width = max(ui_width, 980)
        ui_height = max(ui_height, 680)
        self.root.geometry(f"{ui_width}x{ui_height}+0+0")
        self.root.minsize(980, 680)
        self.api = CoreApi()
        self.status = None
        self.sidebar_collapsed = False
        self._configure_theme()
        self._build_shell()
        self._poll_stop = threading.Event()

    def _configure_theme(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=COLORS["background"], foreground=COLORS["text"], font=(FONT_FAMILY, 9))
        style.configure("TFrame", background=COLORS["background"])
        style.configure("Panel.TFrame", background=COLORS["panel"], borderwidth=1, relief="solid")
        style.configure("Preview.TFrame", background="#070A10", borderwidth=1, relief="solid")
        style.configure("TLabel", background=COLORS["background"], foreground=COLORS["text"])
        style.configure("Text.TLabel", background=COLORS["panel"], foreground=COLORS["text"])
        style.configure("Secondary.TLabel", background=COLORS["panel"], foreground=COLORS["secondary"])
        style.configure("CardTitle.TLabel", background=COLORS["panel"], foreground=COLORS["secondary"], font=(FONT_FAMILY, 8, "bold"))
        style.configure("CardStatus.TLabel", background=COLORS["panel"], foreground=COLORS["text"], font=(FONT_FAMILY, 12, "bold"))
        style.configure("SectionTitle.TLabel", background=COLORS["panel"], foreground=COLORS["text"], font=(FONT_FAMILY, 10, "bold"))
        style.configure("Empty.TLabel", background="#070A10", foreground=COLORS["secondary"], font=(FONT_FAMILY, 11))
        style.configure("Sidebar.TFrame", background=COLORS["sidebar"])
        style.configure("Topbar.TFrame", background=COLORS["sidebar"], borderwidth=1, relief="solid")
        style.configure("TButton", background=COLORS["panel"], foreground=COLORS["text"], borderwidth=1, relief="solid", padding=7)
        style.map("TButton", background=[("active", COLORS["primary"]), ("disabled", "#1F2937")], foreground=[("disabled", COLORS["secondary"])])
        self.root.configure(background=COLORS["background"])

    def _build_shell(self):
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(1, weight=1)
        self.sidebar = ttk.Frame(self.root, style="Sidebar.TFrame", width=210)
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="ns")
        self.sidebar.columnconfigure(0, weight=1)
        logo = ttk.Label(
            self.sidebar,
            text="PANDORA AI",
            style="CardStatus.TLabel",
            anchor="center",
        )
        logo.configure(background=COLORS["sidebar"])
        logo.grid(row=0, column=0, sticky="ew", pady=(14, 12), ipady=6)

        nav = (
            ("Dashboard", "Dashboard"),
            ("Game Monitor", "NOT IMPLEMENTED"),
            ("Bot Control", "Dashboard"),
            ("Recording", "NOT IMPLEMENTED"),
            ("Dataset Manager", "Annotations"),
            ("AI Brain", "NOT IMPLEMENTED"),
            ("Emulator & ADB", "NOT IMPLEMENTED"),
            ("Bug Tracker", "NOT IMPLEMENTED"),
            ("Logs", "NOT IMPLEMENTED"),
            ("Test Manager", "NOT IMPLEMENTED"),
            ("Fix History", "NOT IMPLEMENTED"),
            ("Settings", "NOT IMPLEMENTED"),
        )
        self.nav_buttons = {}
        for index, (label, target) in enumerate(nav, start=1):
            button = tk.Button(
                self.sidebar,
                text=label,
                command=lambda p=target: self.switch_placeholder(p),
                relief="flat",
                anchor="w",
                padx=12,
                pady=7,
                background=COLORS["sidebar"],
                foreground=(
                    COLORS["text"]
                    if target in {"Dashboard", "Annotations"}
                    else COLORS["secondary"]
                ),
                activebackground=COLORS["border"],
                activeforeground=COLORS["text"],
                cursor="hand2",
                borderwidth=0,
                font=(FONT_FAMILY, 9),
            )
            button.grid(row=index, column=0, sticky="ew", padx=8, pady=1)
            self.nav_buttons[label] = button

        topbar = ttk.Frame(self.root, style="Topbar.TFrame")
        topbar.grid(row=0, column=1, sticky="ew")
        topbar.columnconfigure(4, weight=1)
        ttk.Label(topbar, text="CONTROL CENTER", style="SectionTitle.TLabel").grid(
            row=0, column=0, padx=12, pady=10, sticky="w"
        )
        self.top_status = {}
        for column, key in enumerate(("core", "emulator", "ai", "tray"), start=1):
            label = ttk.Label(topbar, text=f"{key.upper()}: -", style="Secondary.TLabel")
            label.grid(row=0, column=column, padx=8)
            self.top_status[key] = label
        ttk.Button(topbar, text="HIDE", command=self.root.withdraw).grid(
            row=0, column=5, padx=(8, 12)
        )

        content = ttk.Frame(self.root)
        content.grid(row=1, column=1, sticky="nsew", padx=12, pady=12)
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        self.dashboard = DashboardPage(content, self.api, self)
        self.dashboard.grid(row=0, column=0, sticky="nsew")
        self.annotation_page = AnnotationPage(content)
        self.annotation_page.grid(row=0, column=0, sticky="nsew")
        self.dashboard.tkraise()

        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)

    def switch_placeholder(self, target: str):
        if target == "Dashboard":
            self.dashboard.tkraise()
            return
        if target == "Annotations":
            self.annotation_page.tkraise()
            return
        if target != "Dashboard":
            self.notify(f"{target} is NOT IMPLEMENTED")

    def notify(self, message: str):
        self.top_status["core"].configure(text=f"NOTIFICATION: {message}")

    def send_pipeline_metrics(
        self,
        base64_ms: float = 0.0,
        decode_ms: float = 0.0,
        resize_ms: float = 0.0,
        draw_ms: float = 0.0,
    ):
        try:
            self.api.post(
                "/metrics/pipeline",
                {
                    "base64_decode_ms": base64_ms,
                    "png_decode_ms": decode_ms,
                    "resize_ms": resize_ms,
                    "draw_ms": draw_ms,
                },
            )
        except Exception:
            pass

    def poll(self):
        while not self._poll_stop.is_set():
            try:
                status = self.api.get_status()
                self.status = status
                self.root.after(0, self.update_status, status)
            except Exception:
                self.status = None
                self.root.after(0, self.update_status, None)
            if (
                self.status is not None
                and self.status.get("running")
                and self.status.get("control_enabled")
                and (self.status.get("last_frame_age_seconds") is None or self.status.get("last_frame_age_seconds") <= 3.0)
            ):
                try:
                    frame = self.api.get_frame()
                    self.root.after(0, self.dashboard.set_frame, frame)
                except Exception:
                    self.root.after(0, self.dashboard.set_frame, None)
            else:
                self.root.after(0, self.dashboard.set_frame, None)
            threading.Event().wait(1.0)

    def update_status(self, status: dict | None):
        self.status = status
        self.dashboard.set_status(status)
        if status is None:
            self.top_status["core"].configure(text="CORE: OFFLINE")
            self.top_status["emulator"].configure(text="EMU: DISCONNECTED")
            self.top_status["ai"].configure(text="AI: NOT IMPLEMENTED")
        else:
            devices = status.get("devices") or []
            connected = any(device.get("status") == "device" for device in devices)
            ai_status = (status.get("ai_modules") or {}).get("vision", {}).get("status")
            self.top_status["core"].configure(text="CORE: ONLINE")
            self.top_status["emulator"].configure(
                text="EMU: CONNECTED" if connected else "EMU: DISCONNECTED"
            )
            self.top_status["ai"].configure(
                text="AI: NOT IMPLEMENTED" if ai_status == "MODULE_NOT_IMPLEMENTED" else "AI: INACTIVE"
            )
        self.top_status["tray"].configure(text="TRAY: NOT IMPLEMENTED")

    def run(self):
        threading.Thread(target=self.poll, name="pandora-ui-poll", daemon=True).start()
        self.root.mainloop()
        self._poll_stop.set()
