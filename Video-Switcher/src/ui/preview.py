import tkinter as tk

import cv2
import numpy as np

from src.core.framing import HEIGHT, SHIFT, WIDTH, Rect, clamp, drag_framing, frame_bounds, render_frame, visible_bounds

ALT = 0x20008
CTRL = 0x4
DESK = "#222329"


def montage_image(frame, raw, framing, viewport, scale, size):
    width, height = size
    image = np.full((height, width, 3), (41, 35, 34), dtype=np.uint8)
    span = visible_bounds(frame_bounds(raw.shape, framing), framing.crop) if raw is not None else None
    if span is not None:
        spill = render_frame(raw, framing, size, scale, (viewport.left, viewport.top))
        sl, st = max(0, round(viewport.left + span.left * scale)), max(0, round(viewport.top + span.top * scale))
        sr = min(width, round(viewport.left + span.right * scale))
        sb = min(height, round(viewport.top + span.bottom * scale))
        if sl < sr and st < sb:
            image[st:sb, sl:sr] = cv2.convertScaleAbs(spill[st:sb, sl:sr], alpha=0.46)

    left, top, right, bottom = map(round, (viewport.left, viewport.top, viewport.right, viewport.bottom))
    x0, y0, x1, y1 = max(0, left), max(0, top), min(width, right), min(height, bottom)
    if x0 < x1 and y0 < y1:
        if frame is None:
            image[y0:y1, x0:x1] = 15
        else:
            view = cv2.resize(frame, (max(1, right-left), max(1, bottom-top)), interpolation=cv2.INTER_LINEAR)
            image[y0:y1, x0:x1] = view[y0-top:y1-top, x0-left:x1-left]
    return image


class Preview(tk.Canvas):
    def __init__(self, parent, apply_framing):
        super().__init__(parent, background=DESK, width=1, height=1, highlightthickness=0, takefocus=True)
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

    def show(self, frame, message, shape=(), framing=None, editing=False, source=None, raw=None):
        width, height = self.winfo_width(), self.winfo_height()
        self.scale = min(width / WIDTH, height / HEIGHT) * 0.81 * self.zoom
        size = (max(1, round(WIDTH * self.scale)), max(1, round(HEIGHT * self.scale)))
        left, top = (width - size[0]) / 2 + self.pan[0], (height - size[1]) / 2 + self.pan[1]
        self.viewport = Rect(left, top, left + size[0], top + size[1])
        spill = raw if editing else None
        layout = (self.viewport, self.scale, width, height, message, framing if editing else None)
        if self.layout != layout or self.frame is not frame or self.raw is not spill:
            self.layout, self.frame = layout, frame
            self.raw = spill
            self.coords(self.text, left + size[0] / 2, top + size[1] / 2)
            self.itemconfigure(self.text, text=message, width=max(1, size[0] - 25))
            self.coords(self.image, width / 2, height / 2)
            self.coords(self.output_border, left, top, left + size[0], top + size[1])
            image = montage_image(frame, spill, framing, self.viewport, self.scale, (width, height))
            self.photo = tk.PhotoImage(data=cv2.imencode(".ppm", image)[1].tobytes(), format="PPM")
            self.itemconfigure(self.image, image=self.photo)

        self.shape, self.framing, self.source = shape, framing, source
        guide = (self.viewport, shape, framing, source) if editing and shape else None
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
        view = self.viewport
        bounds = visible_bounds(frame_bounds(self.shape, self.framing), self.framing.crop)
        x0, x1 = view.left + bounds.left * self.scale, view.left + bounds.right * self.scale
        y0, y1 = view.top + bounds.top * self.scale, view.top + bounds.bottom * self.scale
        if x1 <= x0 or y1 <= y0:
            return
        self.selection = Rect(x0, y0, x1, y1)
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
            self.drag = (self.source, event.x, event.y, self.shape, self.framing, grip, event.state)

    def move(self, event):
        if self.drag is None:
            return
        source, x, y, shape, framing, grip, modifiers = self.drag
        updated = drag_framing(
            framing, shape, grip, (event.x - x) / self.scale, (event.y - y) / self.scale,
            stretch=bool(modifiers & SHIFT), crop=bool(modifiers & ALT),
        )
        if grip == "move" and not event.state & CTRL:
            bounds = visible_bounds(frame_bounds(shape, updated), updated.crop)
            dx = min((-bounds.left, WIDTH - bounds.right), key=abs)
            dy = min((-bounds.top, HEIGHT - bounds.bottom), key=abs)
            threshold = 7 / self.scale
            updated = drag_framing(updated, shape, "move",
                                   dx if abs(dx) <= threshold else 0, dy if abs(dy) <= threshold else 0)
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
                                                        delta[0] * steps, delta[1] * steps))
        return "break"
