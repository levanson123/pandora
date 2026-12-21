from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .theme import COLORS, FONT_FAMILY


class StatusCard(ttk.Frame):
    def __init__(self, parent, title: str, key: str):
        super().__init__(parent)
        self.key = key
        self.configure(style="Panel.TFrame")
        self.columnconfigure(0, weight=1)
        ttk.Label(
            self,
            text=title.upper(),
            style="CardTitle.TLabel",
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 2))
        self.status = ttk.Label(
            self,
            text="-",
            style="CardStatus.TLabel",
            anchor="w",
        )
        self.status.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 2))
        self.description = ttk.Label(
            self,
            text="Waiting for Core",
            style="Secondary.TLabel",
            anchor="w",
        )
        self.description.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))

    def set_status(self, status: str, description: str, color: str):
        self.status.configure(text=status, foreground=color)
        self.description.configure(text=description)
