from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from ...recording.yolo_labels import (
    CLASS_NAMES,
    BoundingBox,
    load_yolo_labels,
    save_yolo_labels,
)
from ..theme import COLORS
from .dashboard import calculate_contain_size, map_preview_point


CLASS_NAMES_UI = ("Dấu chỉ hướng Boss", "Boss", "Trụ sau Boss")
CLASS_COLORS = ("#48cae4", "#ff5a5f", "#ffd166")


class AnnotationPage(ttk.Frame):
    def __init__(self, parent, sessions_root: str | Path = "datasets/sessions"):
        super().__init__(parent)
        self.sessions_root = Path(sessions_root)
        self.session_dir: Path | None = None
        self.image_paths: list[Path] = []
        self.image_index = 0
        self.original_image: Image.Image | None = None
        self.photo = None
        self.boxes: list[BoundingBox] = []
        self.drag_start: tuple[int, int] | None = None
        self.draft_rect = None
        self.image_bounds = (0, 0, 0, 0)
        self._loading = False

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        header = ttk.Frame(self, style="Panel.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(header, text="YOLO ANNOTATION", style="SectionTitle.TLabel").grid(
            row=0, column=0, sticky="w", padx=12, pady=8
        )
        self.session_selector = ttk.Combobox(header, state="readonly", width=42)
        self.session_selector.grid(row=0, column=1, padx=8, pady=8)
        self.session_selector.bind("<<ComboboxSelected>>", self._load_selected_session)
        ttk.Button(header, text="REFRESH", command=self.refresh_sessions).grid(
            row=0, column=2, padx=8, pady=8
        )
        header.columnconfigure(1, weight=1)

        body = ttk.Frame(self)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        image_panel = ttk.Frame(body, style="Panel.TFrame")
        image_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        image_panel.columnconfigure(0, weight=1)
        image_panel.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            image_panel,
            background="#070A10",
            highlightthickness=0,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        self.canvas.bind("<Configure>", self._redraw)
        self.canvas.bind("<ButtonPress-1>", self._begin_box)
        self.canvas.bind("<B1-Motion>", self._update_box)
        self.canvas.bind("<ButtonRelease-1>", self._finish_box)

        self.image_status = ttk.Label(
            image_panel,
            text="Select a recorded session",
            style="Secondary.TLabel",
        )
        self.image_status.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))

        tools = ttk.Frame(body, style="Panel.TFrame", width=260)
        tools.grid(row=0, column=1, sticky="ns")
        tools.grid_propagate(False)
        ttk.Label(tools, text="CLASS", style="SectionTitle.TLabel").pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        self.class_selector = ttk.Combobox(
            tools,
            state="readonly",
            values=CLASS_NAMES_UI,
        )
        self.class_selector.current(0)
        self.class_selector.pack(fill="x", padx=12, pady=(0, 10))
        ttk.Label(
            tools,
            text="Label the boss direction marker, boss, and tower that appears afterward.",
            style="Secondary.TLabel",
            wraplength=230,
        ).pack(anchor="w", padx=12, pady=(0, 10))
        ttk.Label(tools, text="BOXES", style="SectionTitle.TLabel").pack(
            anchor="w", padx=12, pady=(4, 4)
        )
        self.box_list = tk.Listbox(
            tools,
            height=12,
            background=COLORS["panel"],
            foreground=COLORS["text"],
            selectbackground=COLORS["primary"],
            relief="flat",
            borderwidth=0,
        )
        self.box_list.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        ttk.Button(tools, text="DELETE SELECTED", command=self.delete_selected).pack(
            fill="x", padx=12, pady=3
        )
        ttk.Button(tools, text="UNDO LAST BOX", command=self.undo_last).pack(
            fill="x", padx=12, pady=3
        )
        ttk.Button(tools, text="SAVE LABEL", command=self.save_current).pack(
            fill="x", padx=12, pady=(3, 10)
        )

        navigation = ttk.Frame(tools)
        navigation.pack(fill="x", padx=12, pady=(0, 6))
        ttk.Button(navigation, text="PREVIOUS", command=self.previous_image).pack(
            side="left", expand=True, fill="x", padx=(0, 4)
        )
        ttk.Button(navigation, text="NEXT", command=self.next_image).pack(
            side="left", expand=True, fill="x", padx=(4, 0)
        )
        ttk.Button(tools, text="NEXT UNLABELED", command=self.next_unlabeled).pack(
            fill="x", padx=12, pady=(0, 10)
        )
        self.status = ttk.Label(
            tools,
            text=f"Class IDs: {', '.join(f'{index}={name}' for index, name in enumerate(CLASS_NAMES))}",
            style="Secondary.TLabel",
            wraplength=230,
        )
        self.status.pack(anchor="w", padx=12, pady=(0, 10))

        self.refresh_sessions()

    def refresh_sessions(self):
        sessions = []
        if self.sessions_root.is_dir():
            sessions = sorted(
                (
                    folder
                    for folder in self.sessions_root.iterdir()
                    if folder.is_dir() and (folder / "frames").is_dir()
                ),
                key=lambda folder: folder.name,
                reverse=True,
            )
        self.session_selector["values"] = [folder.name for folder in sessions]
        if not sessions:
            self.session_selector.set("")
            self._clear_image("No recording sessions found")
            return
        if self.session_dir not in sessions:
            self.session_selector.current(0)
            self._load_session(sessions[0])
        elif self.session_selector.get() not in self.session_selector["values"]:
            self.session_selector.set(self.session_dir.name)

    def _load_selected_session(self, _event=None):
        name = self.session_selector.get()
        if not name or Path(name).name != name:
            return
        self._load_session(self.sessions_root / name)

    def _load_session(self, session_dir: Path):
        frame_dir = session_dir / "frames"
        image_paths = sorted(frame_dir.glob("*.png"))
        if not image_paths:
            self._clear_image("The selected session has no PNG frames")
            return
        self.session_dir = session_dir
        self.image_paths = image_paths
        self.image_index = 0
        self._show_image()

    def _show_image(self):
        if not self.image_paths or self.session_dir is None:
            self._clear_image("No PNG images in this session")
            return
        session_dir = self.session_dir
        self._loading = True
        try:
            with Image.open(self.image_paths[self.image_index]) as image:
                original_image = image.convert("RGB")
            self.original_image = original_image
            self.boxes = load_yolo_labels(
                session_dir,
                self.image_paths[self.image_index].name,
                original_image.size,
            )
            self._refresh_box_list()
            self._redraw()
            self.image_status.configure(
                text=(
                    f"{session_dir.name} · {self.image_index + 1}/"
                    f"{len(self.image_paths)} · "
                    f"{self.image_paths[self.image_index].name} · "
                    f"{original_image.width}x{original_image.height}"
                )
            )
        except (OSError, ValueError) as exc:
            self.original_image = None
            self.boxes = []
            self.canvas.delete("all")
            self.box_list.delete(0, tk.END)
            self.image_status.configure(text="Could not load image or YOLO labels")
            self.status.configure(text=str(exc))
        finally:
            self._loading = False

    def _clear_image(self, message: str):
        self.session_dir = None
        self.image_paths = []
        self.image_index = 0
        self.original_image = None
        self.boxes = []
        self.canvas.delete("all")
        self.box_list.delete(0, tk.END)
        self.image_status.configure(text=message)

    def _redraw(self, _event=None):
        self.canvas.delete("image")
        self.canvas.delete("box")
        if self.original_image is None:
            return
        canvas_width = max(1, self.canvas.winfo_width())
        canvas_height = max(1, self.canvas.winfo_height())
        image_width, image_height = self.original_image.size
        display_width, display_height = calculate_contain_size(
            image_width,
            image_height,
            canvas_width,
            canvas_height,
        )
        left = (canvas_width - display_width) // 2
        top = (canvas_height - display_height) // 2
        self.image_bounds = (left, top, display_width, display_height)
        resized = self.original_image.resize((display_width, display_height), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(resized)
        self.canvas.create_image(left, top, image=self.photo, anchor="nw", tags=("image",))
        for box in self.boxes:
            self._draw_box(box)
        self.canvas.tag_raise("draft_box")

    def _canvas_point(self, event) -> tuple[int, int] | None:
        if self.original_image is None:
            return None
        return map_preview_point(
            event.x,
            event.y,
            self.canvas.winfo_width(),
            self.canvas.winfo_height(),
            self.original_image.width,
            self.original_image.height,
        )

    def _begin_box(self, event):
        point = self._canvas_point(event)
        self.drag_start = point

    def _update_box(self, event):
        if self.drag_start is None:
            return
        point = self._canvas_point(event)
        if point is None:
            return
        self.canvas.delete("draft_box")
        x1, y1 = self._to_canvas_point(*self.drag_start)
        x2, y2 = self._to_canvas_point(*point)
        self.canvas.create_rectangle(
            x1,
            y1,
            x2,
            y2,
            outline=CLASS_COLORS[self.class_selector.current()],
            width=2,
            tags=("draft_box",),
        )

    def _finish_box(self, event):
        start = self.drag_start
        self.drag_start = None
        self.canvas.delete("draft_box")
        end = self._canvas_point(event)
        if start is None or end is None or self.original_image is None:
            return
        x1, x2 = sorted((start[0], end[0]))
        y1, y2 = sorted((start[1], end[1]))
        if x2 - x1 < 2 or y2 - y1 < 2:
            return
        box = BoundingBox(self.class_selector.current(), x1, y1, x2, y2)
        self.boxes.append(box)
        self._refresh_box_list()
        self._redraw()
        self.save_current()

    def _to_canvas_point(self, x: int, y: int) -> tuple[int, int]:
        if self.original_image is None:
            raise RuntimeError("No image is loaded")
        left, top, display_width, display_height = self.image_bounds
        image_width, image_height = self.original_image.size
        return (
            left + round(x * display_width / image_width),
            top + round(y * display_height / image_height),
        )

    def _draw_box(self, box: BoundingBox):
        x1, y1 = self._to_canvas_point(box.x1, box.y1)
        x2, y2 = self._to_canvas_point(box.x2, box.y2)
        color = CLASS_COLORS[box.class_id]
        self.canvas.create_rectangle(
            x1,
            y1,
            x2,
            y2,
            outline=color,
            width=2,
            tags=("box",),
        )
        self.canvas.create_text(
            x1 + 4,
            y1 + 3,
            text=CLASS_NAMES_UI[box.class_id],
            fill=color,
            anchor="nw",
            tags=("box",),
        )

    def _refresh_box_list(self):
        self.box_list.delete(0, tk.END)
        for index, box in enumerate(self.boxes, start=1):
            self.box_list.insert(
                tk.END,
                f"{index}. {CLASS_NAMES_UI[box.class_id]} "
                f"({box.x1},{box.y1})–({box.x2},{box.y2})",
            )

    def save_current(self):
        if (
            self._loading
            or self.session_dir is None
            or self.original_image is None
            or not self.image_paths
        ):
            return
        session_dir = self.session_dir
        try:
            path = save_yolo_labels(
                session_dir,
                self.image_paths[self.image_index].name,
                self.boxes,
                self.original_image.size,
            )
        except (OSError, ValueError) as exc:
            self.status.configure(text=f"Save failed: {exc}")
            return
        self.status.configure(
            text=f"Saved {len(self.boxes)} box(es) · {path.relative_to(session_dir)}"
        )

    def delete_selected(self):
        selected = self.box_list.curselection()
        if not selected:
            return
        del self.boxes[selected[0]]
        self._refresh_box_list()
        self._redraw()
        self.save_current()

    def undo_last(self):
        if not self.boxes:
            return
        self.boxes.pop()
        self._refresh_box_list()
        self._redraw()
        self.save_current()

    def previous_image(self):
        self._change_image(-1)

    def next_image(self):
        self._change_image(1)

    def next_unlabeled(self):
        if not self.image_paths or self.session_dir is None:
            return
        for offset in range(1, len(self.image_paths) + 1):
            index = self.image_index + offset
            if index >= len(self.image_paths):
                break
            label_path = (
                self.session_dir
                / "labels"
                / f"{self.image_paths[index].stem}.txt"
            )
            if not label_path.exists():
                self.image_index = index
                self._show_image()
                return
        self.status.configure(text="No later unlabeled images")

    def _change_image(self, offset: int):
        if not self.image_paths:
            return
        next_index = self.image_index + offset
        if not 0 <= next_index < len(self.image_paths):
            return
        self.image_index = next_index
        self._show_image()
