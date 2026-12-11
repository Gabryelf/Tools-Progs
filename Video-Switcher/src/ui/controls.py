import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from src.core.framing import MAX_ZOOM, MIN_ZOOM, Framing, clamp


class FramingControls(ttk.Frame):
    def __init__(self, parent, mirror, on_change):
        super().__init__(parent, padding=(12, 12, 12, 6), style="Card.TFrame")
        self.columnconfigure(1, weight=1)
        self.on_change = on_change
        self.zoom = tk.DoubleVar(value=1.0)
        self.x = tk.DoubleVar()
        self.y = tk.DoubleVar()
        self.mirror = tk.BooleanVar(value=mirror)
        self.transform = Framing(mirror=mirror)
        self.syncing = False
        self.zoom_text = tk.StringVar(value="1,00×")

        for row, (label, variable, minimum, maximum) in enumerate((
            ("Зум", self.zoom, MIN_ZOOM, MAX_ZOOM),
            ("По горизонтали", self.x, -200, 200),
            ("По вертикали", self.y, -200, 200),
        )):
            ttk.Label(self, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=6)
            ttk.Scale(self, variable=variable, from_=minimum, to=maximum, command=self.changed).grid(
                row=row, column=1, columnspan=2 if row else 1, sticky="ew", padx=(8, 0)
            )
        ttk.Label(self, textvariable=self.zoom_text, width=6, anchor="e", style="Card.TLabel").grid(
            row=0, column=2, sticky="e"
        )
        ttk.Checkbutton(self, text="Зеркалить", variable=self.mirror, command=self.changed).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        ttk.Button(self, text="Сбросить кадр", command=self.reset).grid(
            row=4, column=0, columnspan=3, sticky="ew", pady=(8, 4)
        )

    def changed(self, _value=None):
        if self.syncing:
            return
        self.transform = replace(self.transform, zoom=self.zoom.get(), x=self.x.get(),
                                 y=self.y.get(), mirror=self.mirror.get())
        self.zoom_text.set(f"{self.zoom.get():.2f}×".replace(".", ","))
        self.on_change()

    def reset(self):
        self.set_value(Framing(mirror=self.mirror.get()))
        self.on_change()

    def value(self):
        return self.transform

    def set_value(self, framing):
        self.syncing = True
        self.transform = framing
        self.zoom.set(framing.zoom)
        self.x.set(framing.x)
        self.y.set(framing.y)
        self.mirror.set(framing.mirror)
        self.zoom_text.set(f"{framing.zoom:.2f}×".replace(".", ","))
        self.syncing = False


def display_time(frame, fps):
    seconds = int(frame / fps) if fps else 0
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


class Transport(ttk.Frame):
    def __init__(self, parent, toggle, step, seek):
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(3, weight=1)
        self.seek = seek
        self.total = self.fps = 0
        self.dragging = False
        self.position = tk.DoubleVar()
        self.timecode = tk.StringVar(value="00:00 / 00:00")
        self.pause = ttk.Button(self, text="Пауза", width=11, command=toggle)
        previous = ttk.Button(self, text="‹ Кадр", command=lambda: step(-1))
        following = ttk.Button(self, text="Кадр ›", command=lambda: step(1))
        self.buttons = (self.pause, previous, following)
        for column, button in enumerate(self.buttons):
            button.grid(row=0, column=column, padx=(0, 5))
        self.scale = ttk.Scale(self, variable=self.position, from_=0, to=1, takefocus=True)
        self.scale.grid(row=0, column=3, sticky="ew", padx=(4, 8))
        self.scale.bind("<ButtonPress-1>", self.scrub)
        self.scale.bind("<B1-Motion>", self.scrub)
        self.scale.bind("<ButtonRelease-1>", self.commit)
        self.scale.bind("<Left>", lambda _event: step(-1))
        self.scale.bind("<Right>", lambda _event: step(1))
        ttk.Label(self, textvariable=self.timecode, style="Output.TLabel").grid(row=0, column=4, sticky="e")

    def render(self, result, enabled, paused, pending):
        total, rate = (result.total_frames, result.media_fps) if enabled else (0, 0)
        if total != self.total:
            self.scale.configure(to=max(total - 1, 1))
        self.total, self.fps = total, rate
        if not enabled:
            self.dragging = False
        self.pause.configure(text="Продолжить" if paused else "Пауза")
        self.pause.state(["!disabled"] if enabled else ["disabled"])
        for widget in (*self.buttons[1:], self.scale):
            widget.state(["!disabled"] if total > 1 else ["disabled"])
        if not self.dragging and not pending:
            self.position.set(result.position if enabled else 0)
        self.show_time()

    def show_time(self):
        position = round(self.position.get())
        elapsed = display_time(position, self.fps)
        total = display_time(self.total, self.fps)
        frame = f"  ·  {position + 1}/{self.total}" if self.total else ""
        self.timecode.set(f"{elapsed} / {total}{frame}")

    def scrub(self, event):
        if self.total > 1:
            self.scale.focus_set()
            self.dragging = True
            fraction = clamp((event.x - 8) / max(1, self.scale.winfo_width() - 16), 0, 1)
            self.position.set(round(fraction * (self.total - 1)))
            self.show_time()
        return "break"

    def commit(self, event):
        if self.dragging:
            self.scrub(event)
            self.dragging = False
            self.seek(round(self.position.get()))
        return "break"
