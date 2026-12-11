import math
import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from src.core.framing import MAX_ZOOM, MIN_ZOOM, Framing, clamp
from src.ui.theme import ACCENT_HOVER, CONTROL, MUTED, SURFACE, TEXT


class Slider(tk.Canvas):
    def __init__(self, parent, variable, minimum, maximum, command=None):
        super().__init__(parent, height=18, width=75, background=SURFACE, highlightthickness=0, takefocus=True)
        self.variable, self.minimum, self.maximum = variable, minimum, maximum
        self.command = command
        self.enabled = True
        self.track = self.create_line(0, 0, 0, 0, fill=CONTROL, width=4, capstyle="round")
        self.fill = self.create_line(0, 0, 0, 0, fill=ACCENT_HOVER, width=4, capstyle="round")
        self.thumb = self.create_line(0, 0, 0, 0, fill=TEXT, width=10, capstyle="round")
        self.trace = variable.trace_add("write", self.redraw)
        self.bind("<Configure>", self.redraw)
        self.bind("<ButtonPress-1>", self.move)
        self.bind("<B1-Motion>", self.move)
        self.bind("<FocusIn>", self.redraw)
        self.bind("<FocusOut>", self.redraw)
        self.bind("<Left>", lambda _event: self.nudge(-1))
        self.bind("<Right>", lambda _event: self.nudge(1))

    def point(self, value):
        span = max(1, self.winfo_width() - 22)
        fraction = clamp((value - self.minimum) / (self.maximum - self.minimum), 0, 1)
        return 11 + span * fraction, self.winfo_height() / 2

    def value_at(self, x):
        start, _ = self.point(self.minimum)
        end, _ = self.point(self.maximum)
        fraction = clamp((x - start) / max(1, end - start), 0, 1)
        return self.minimum + fraction * (self.maximum - self.minimum)

    def set_range(self, maximum):
        self.maximum = maximum
        self.redraw()

    def set_enabled(self, enabled):
        if self.enabled != enabled:
            self.enabled = enabled
            self.redraw()

    def redraw(self, *_args):
        start, y = self.point(self.minimum)
        end, _ = self.point(self.maximum)
        x, _ = self.point(self.variable.get())
        self.coords(self.track, start, y, end, y)
        self.coords(self.fill, start, y, x, y)
        self.coords(self.thumb, x - 5, y, x + 5, y)
        self.itemconfigure(self.fill, state="normal" if self.enabled and x > start else "hidden")
        color = ACCENT_HOVER if self.focus_get() == self else TEXT
        self.itemconfigure(self.thumb, fill=color if self.enabled else MUTED)

    def move(self, event):
        if self.enabled:
            self.focus_set()
            self.set_value(self.value_at(event.x))
        return "break"

    def nudge(self, direction):
        if self.enabled:
            self.set_value(self.variable.get() + direction * (self.maximum - self.minimum) / 100)
        return "break"

    def set_value(self, value):
        self.variable.set(clamp(value, self.minimum, self.maximum))
        if self.command:
            self.command()

    def destroy(self):
        self.variable.trace_remove("write", self.trace)
        super().destroy()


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
        self.zoom_text = tk.StringVar(value="1")

        for row, (label, variable, minimum, maximum) in enumerate((
            ("Зум", self.zoom, MIN_ZOOM, MAX_ZOOM),
            ("По горизонтали", self.x, -200, 200),
            ("По вертикали", self.y, -200, 200),
        )):
            ttk.Label(self, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=6)
            Slider(self, variable, minimum, maximum, command=self.changed).grid(
                row=row, column=1, columnspan=2 if row else 1, sticky="ew", padx=(8, 0)
            )
        self.zoom_input = ttk.Entry(self, textvariable=self.zoom_text, width=6, justify="right")
        self.zoom_input.grid(row=0, column=2, sticky="e", padx=(6, 0))
        self.zoom_input.bind("<Return>", self.commit_zoom)
        self.zoom_input.bind("<FocusOut>", self.commit_zoom)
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
        self.update_zoom_text(self.zoom.get())
        self.on_change()

    def update_zoom_text(self, zoom):
        self.zoom_text.set(f"{zoom:.4g}".replace(".", ","))

    def commit_zoom(self, _event=None):
        try:
            zoom = float(self.zoom_text.get().strip().replace(",", "."))
        except ValueError:
            zoom = self.transform.zoom
        if not math.isfinite(zoom):
            zoom = self.transform.zoom
        zoom = clamp(zoom, MIN_ZOOM, MAX_ZOOM)
        if zoom != self.transform.zoom:
            self.zoom.set(zoom)
            self.changed()
        else:
            self.update_zoom_text(zoom)
        return "break"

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
        self.update_zoom_text(framing.zoom)
        self.syncing = False


def display_time(frame, fps):
    seconds = int(frame / fps) if fps else 0
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


class Transport(ttk.Frame):
    def __init__(self, parent, toggle, step, seek):
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(1, weight=1)
        self.seek = seek
        self.total = self.fps = 0
        self.dragging = False
        self.position = tk.DoubleVar()
        self.timecode = tk.StringVar(value="00:00 / 00:00")
        self.pause = ttk.Button(self, text="Пауза", width=11, command=toggle)
        self.pause.grid(row=0, column=0, padx=(0, 5))
        self.scale = Slider(self, self.position, 0, 1)
        self.scale.grid(row=0, column=1, sticky="ew", padx=(4, 8))
        self.scale.bind("<ButtonPress-1>", self.scrub)
        self.scale.bind("<B1-Motion>", self.scrub)
        self.scale.bind("<ButtonRelease-1>", self.commit)
        self.scale.bind("<Left>", lambda _event: step(-1))
        self.scale.bind("<Right>", lambda _event: step(1))
        ttk.Label(self, textvariable=self.timecode, style="Output.TLabel").grid(row=0, column=2, sticky="e")

    def render(self, result, enabled, paused, pending):
        total, rate = (result.total_frames, result.media_fps) if enabled else (0, 0)
        if total != self.total:
            self.scale.set_range(max(total - 1, 1))
        self.total, self.fps = total, rate
        if not enabled:
            self.dragging = False
        self.pause.configure(text="Продолжить" if paused else "Пауза")
        self.pause.state(["!disabled"] if enabled else ["disabled"])
        self.scale.set_enabled(total > 1)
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
            if not self.dragging:
                self.scale.focus_set()
            self.dragging = True
            self.move_to_pointer(event, scrubbing=True)
        return "break"

    def move_to_pointer(self, event, *, scrubbing):
        frame = round(self.scale.value_at(event.x))
        self.position.set(frame)
        self.show_time()
        self.seek(frame, scrubbing=scrubbing)

    def commit(self, event):
        if self.dragging:
            self.dragging = False
            self.move_to_pointer(event, scrubbing=False)
        return "break"
