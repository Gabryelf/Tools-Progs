import tkinter as tk

import cv2
import numpy as np

from src.ui.theme import SCREEN

from src.core.framing import (
    DEFAULT_OUTPUT_SIZE, SHIFT, Rect, clamp, drag_framing, frame_bounds, render_frame, snap_drag, visible_bounds,
)

ALT = 0x20000  # Windows Tk reports Num Lock separately as Mod1 (0x8).
CTRL = 0x4


def to_view(bounds, viewport, scale):
    return Rect(viewport.left + bounds.left * scale, viewport.top + bounds.top * scale,
                viewport.left + bounds.right * scale, viewport.top + bounds.bottom * scale)


def montage_image(frame, raw, framing, viewport, scale, size, output_size):
    width, height = size
    image = np.full((height, width, 3), (26, 20, 19), dtype=np.uint8)
    left, top, right, bottom = map(round, (viewport.left, viewport.top, viewport.right, viewport.bottom))
    if raw is not None:
        span = to_view(visible_bounds(frame_bounds(raw.shape, framing, output_size), framing.crop), viewport, scale)
        sl, st = max(0, round(span.left)), max(0, round(span.top))
        sr, sb = min(width, round(span.right)), min(height, round(span.bottom))
        overflow = (
            (sl, st, sr, min(sb, top)),
            (sl, max(st, bottom), sr, sb),
            (sl, max(st, top), min(sr, left), min(sb, bottom)),
            (max(sl, right), max(st, top), sr, min(sb, bottom)),
        )
        regions = [(x0, y0, x1, y1) for x0, y0, x1, y1 in overflow if x0 < x1 and y0 < y1]
        if regions:
            spill = render_frame(raw, framing, size, scale, (viewport.left, viewport.top), output_size)
            for x0, y0, x1, y1 in regions:
                dark = cv2.convertScaleAbs(spill[y0:y1, x0:x1], alpha=0.36)
                y, x = np.ogrid[y0:y1, x0:x1]
                stripes = (x + y) % 18 < 7
                dark[stripes] = cv2.add(dark, (54, 54, 54, 0))[stripes]
                image[y0:y1, x0:x1] = dark

    x0, y0, x1, y1 = max(0, left), max(0, top), min(width, right), min(height, bottom)
    if x0 < x1 and y0 < y1:
        if frame is None:
            image[y0:y1, x0:x1] = 15
        else:
            view = cv2.resize(frame, (right - left, bottom - top), interpolation=cv2.INTER_LINEAR)
            image[y0:y1, x0:x1] = view[y0-top:y1-top, x0-left:x1-left]
    return image


class Preview(tk.Canvas):
    def __init__(self, parent, apply_framing):
        super().__init__(parent, background=SCREEN, width=1, height=1, highlightthickness=0, takefocus=True)
        self.apply_framing = apply_framing
        self.image = self.create_image(0, 0)
        self.output_border = self.create_rectangle(0, 0, 0, 0, outline="#787b86", width=1)
        self.text = self.create_text(0, 0, font=("Segoe UI", 11), fill="#bababa", justify="center")
        self.photo = self.frame = self.layout = self.guide = self.drag = self.selection = None
        self.shape = ()
        self.grips = {}
        self.scale = 1.0
        self.zoom = 1.0
        self.pan = (0, 0)
        self.pan_drag = None
        self.raw = None
        self.viewport = Rect(0, 0, 1, 1)
        self.output_size = DEFAULT_OUTPUT_SIZE
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.move)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Motion>", self.hover)
        self.bind("<MouseWheel>", lambda event: self.zoom_by(1.16 if event.delta > 0 else 1 / 1.16))
        self.bind("<ButtonPress-2>", self.start_pan)
        self.bind("<B2-Motion>", self.move_pan)
        self.bind("<ButtonRelease-2>", self.stop_pan)
        self.bind("<space>", self.reset_view)
        for key, delta in {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}.items():
            self.bind(f"<{key}>", lambda event, movement=delta: self.nudge(event, movement))

    def show(self, frame, message, shape=(), framing=None, editing=False, source=None, raw=None,
             *, output_size=DEFAULT_OUTPUT_SIZE):
        width, height = self.winfo_width(), self.winfo_height()
        if output_size != self.output_size:
            self.output_size = output_size
            self.drag = None
        output_w, output_h = output_size
        self.scale = min(width / output_w, height / output_h) * 0.81 * self.zoom
        size = (max(1, round(output_w * self.scale)), max(1, round(output_h * self.scale)))
        left, top = (width - size[0]) / 2 + self.pan[0], (height - size[1]) / 2 + self.pan[1]
        self.viewport = Rect(left, top, left + size[0], top + size[1])
        spill = raw if editing else None
        layout = (self.viewport, self.scale, width, height, message, framing if editing else None, output_size)
        if self.layout != layout or self.frame is not frame or self.raw is not spill:
            self.layout, self.frame = layout, frame
            self.raw = spill
            self.coords(self.text, left + size[0] / 2, top + size[1] / 2)
            self.itemconfigure(self.text, text=message, width=max(1, size[0] - 25))
            self.coords(self.image, width / 2, height / 2)
            self.coords(self.output_border, left, top, left + size[0], top + size[1])
            image = montage_image(frame, spill, framing, self.viewport, self.scale, (width, height), output_size)
            self.photo = tk.PhotoImage(data=cv2.imencode(".ppm", image)[1].tobytes(), format="PPM")
            self.itemconfigure(self.image, image=self.photo)

        self.shape, self.framing, self.source = shape, framing, source
        guide = (self.viewport, shape, framing, source, output_size) if editing and shape else None
        if guide != self.guide:
            self.guide = guide
            self.redraw_guide()
        if not guide or (self.drag and self.drag[0] != source):
            self.drag = None

    def redraw_guide(self):
        self.delete("guide")
        self.grips.clear()
        self.selection = None
        if not self.guide:
            self.configure(cursor="")
            return
        bounds = visible_bounds(frame_bounds(self.shape, self.framing, self.output_size), self.framing.crop)
        selection = to_view(bounds, self.viewport, self.scale)
        x0, y0, x1, y1 = selection.left, selection.top, selection.right, selection.bottom
        if x1 <= x0 or y1 <= y0:
            return
        self.selection = selection
        color = "#ff6269"
        sides = ((x0, y0, x0, y1), (x0, y0, x1, y0), (x1, y0, x1, y1), (x0, y1, x1, y1))
        for side, crop in zip(sides, self.framing.crop):
            self.create_line(*side, fill="#70d969" if crop else color, width=2, tags="guide")
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        self.grips = {
            "nw": (x0, y0), "n": (cx, y0), "ne": (x1, y0), "e": (x1, cy),
            "se": (x1, y1), "s": (cx, y1), "sw": (x0, y1), "w": (x0, cy),
        }
        for x, y in self.grips.values():
            self.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill=color, outline="#1c1c1c", tags="guide")

    def target(self, event):
        for grip, (x, y) in self.grips.items():
            if abs(x - event.x) <= 8 and abs(y - event.y) <= 8:
                return grip
        rect = self.selection
        if rect and rect.left < event.x < rect.right and rect.top < event.y < rect.bottom:
            return "move"
        return ""

    def hover(self, event):
        grip = self.target(event)
        cursors = {"n": "size_ns", "s": "size_ns", "e": "size_we", "w": "size_we",
                   "nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw",
                   "move": "fleur"}
        self.configure(cursor=cursors.get(grip, ""))

    def press(self, event):
        self.focus_set()
        grip = self.target(event)
        if grip:
            self.drag = (self.source, event.x, event.y, self.shape, self.framing, grip)

    def move(self, event):
        if self.drag is None:
            return
        source, x, y, shape, framing, grip = self.drag
        cropping = bool(event.state & ALT)
        updated = snap_drag(
            framing, shape, grip, (event.x - x) / self.scale, (event.y - y) / self.scale,
            0 if event.state & CTRL else 8 / self.scale,
            stretch=bool(event.state & SHIFT) and not cropping, crop=cropping, output_size=self.output_size,
        )
        self.apply_framing(source, updated)

    def release(self, event):
        self.drag = None
        self.hover(event)

    def zoom_by(self, factor):
        self.zoom = clamp(self.zoom * factor, 0.28, 2.3)
        return "break"

    def reset_view(self, _event=None):
        self.zoom, self.pan = 1.0, (0, 0)
        return "break"

    def start_pan(self, event):
        self.pan_drag = (event.x, event.y, *self.pan)
        self.configure(cursor="fleur")

    def move_pan(self, event):
        if self.pan_drag:
            x, y, pan_x, pan_y = self.pan_drag
            self.pan = (pan_x + event.x - x, pan_y + event.y - y)

    def stop_pan(self, event):
        self.pan_drag = None
        self.hover(event)

    def nudge(self, event, delta):
        if self.guide:
            steps = 10 if event.state & SHIFT else 1
            self.apply_framing(self.source, drag_framing(self.framing, self.shape, "move",
                                                        delta[0] * steps, delta[1] * steps,
                                                        output_size=self.output_size))
        return "break"
