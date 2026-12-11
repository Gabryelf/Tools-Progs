from dataclasses import dataclass, replace
from math import gcd, lcm
import re

import cv2
import numpy as np

OUTPUT_SIZES = {"4:3": (640, 480), "16:9": (960, 540), "1:1": (480, 480), "9:16": (540, 960)}
DEFAULT_OUTPUT_FORMAT = "4:3"
DEFAULT_OUTPUT_SIZE = OUTPUT_SIZES[DEFAULT_OUTPUT_FORMAT]
MIN_ZOOM, MAX_ZOOM = 0.25, 4.0
SHIFT = 0x0001


def parse_output_ratio(text):
    match = re.fullmatch(r"\s*([0-9]{1,5})\s*[:/]\s*([0-9]{1,5})\s*", text)
    width, height = map(int, match.groups()) if match else (0, 0)
    if not width or not height:
        raise ValueError("Введите соотношение сторон, например 4:3 или 21:9.")
    factor = gcd(width, height)
    width, height = width // factor, height // factor
    label = f"{width}:{height}"
    if label in OUTPUT_SIZES:
        return label, OUTPUT_SIZES[label]

    # Keep custom canvas dimensions aligned without changing the entered ratio.
    step = lcm(4 // gcd(width, 4), 2 // gcd(height, 2))
    min_scale = (64 + min(width, height) * step - 1) // (min(width, height) * step)
    max_scale = 1920 // (max(width, height) * step)
    if max_scale < min_scale:
        raise ValueError("Это соотношение слишком широкое, узкое или дробное для выходного кадра.")
    scale = step * clamp(round(960 / (max(width, height) * step)), min_scale, max_scale)
    return label, (width * scale, height * scale)


@dataclass(frozen=True)
class Framing:
    zoom: float = 1.0
    x: float = 0.0
    y: float = 0.0
    mirror: bool = False
    stretch_x: float = 1.0
    stretch_y: float = 1.0
    crop: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    fill: bool = True


@dataclass(frozen=True)
class Rect:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top


def frame_bounds(shape, framing, output_size=DEFAULT_OUTPUT_SIZE):
    height, width = shape[:2]
    output_w, output_h = output_size
    fit = max if framing.fill else min
    scale = fit(output_w / width, output_h / height) * framing.zoom
    scaled_w, scaled_h = width * scale * framing.stretch_x, height * scale * framing.stretch_y
    center_x = output_w * (0.5 + framing.x / 200)
    center_y = output_h * (0.5 + framing.y / 200)
    return Rect(center_x - scaled_w / 2, center_y - scaled_h / 2,
                center_x + scaled_w / 2, center_y + scaled_h / 2)


def visible_bounds(bounds, crop):
    left, top, right, bottom = crop
    return Rect(bounds.left + bounds.width * left, bounds.top + bounds.height * top,
                bounds.right - bounds.width * right, bounds.bottom - bounds.height * bottom)


def render_frame(frame, framing, size, scale=1.0, origin=(0.0, 0.0), output_size=DEFAULT_OUTPUT_SIZE):
    height, width = frame.shape[:2]
    bounds = frame_bounds(frame.shape, framing, output_size)
    crop_l, crop_t, crop_r, crop_b = framing.crop
    left, top = round(crop_l * width), round(crop_t * height)
    right, bottom = width - round(crop_r * width), height - round(crop_b * height)
    frame = cv2.flip(frame, 1) if framing.mirror else frame
    visible = frame[top:bottom, left:right]
    if not visible.size:
        return np.zeros((size[1], size[0], 3), dtype=np.uint8)
    scale_x, scale_y = bounds.width / width, bounds.height / height
    # Align pixel centers so an untransformed frame lands exactly on the output grid.
    matrix = np.array([
        [scale_x * scale, 0, origin[0] + (bounds.left + scale_x * (left + 0.5)) * scale - 0.5],
        [0, scale_y * scale, origin[1] + (bounds.top + scale_y * (top + 0.5)) * scale - 0.5],
    ])
    x0 = clamp(round(origin[0] + (bounds.left + scale_x * left) * scale), 0, size[0])
    x1 = clamp(round(origin[0] + (bounds.left + scale_x * right) * scale), x0, size[0])
    y0 = clamp(round(origin[1] + (bounds.top + scale_y * top) * scale), 0, size[1])
    y1 = clamp(round(origin[1] + (bounds.top + scale_y * bottom) * scale), y0, size[1])
    image = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    if x0 < x1 and y0 < y1:
        matrix[:, 2] -= (x0, y0)
        image[y0:y1, x0:x1] = cv2.warpAffine(
            visible, matrix, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
    return image


def frame_output(frame, framing, output_size=DEFAULT_OUTPUT_SIZE):
    return render_frame(frame, framing, output_size, output_size=output_size)


def clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def center_framing(shape, framing, output_size=DEFAULT_OUTPUT_SIZE):
    width, height = output_size
    bounds = visible_bounds(frame_bounds(shape, framing, output_size), framing.crop)
    return replace(framing, x=framing.x + (width - bounds.left - bounds.right) / width * 100,
                   y=framing.y + (height - bounds.top - bounds.bottom) / height * 100)


def fit_framing(shape, framing, mode, output_size=DEFAULT_OUTPUT_SIZE):
    width, height = output_size
    base = replace(framing, zoom=1.0, x=0.0, y=0.0, stretch_x=1.0, stretch_y=1.0)
    if mode == "stretch":
        base = replace(base, crop=(0.0, 0.0, 0.0, 0.0))
    visible = visible_bounds(frame_bounds(shape, base, output_size), base.crop)
    sx, sy = width / visible.width, height / visible.height
    zoom = {"fit": min(sx, sy), "height": sy, "cover": max(sx, sy), "stretch": min(sx, sy)}[mode]
    slider_zoom = clamp(zoom, MIN_ZOOM, MAX_ZOOM)
    fitted = replace(base, zoom=slider_zoom, stretch_x=(sx if mode == "stretch" else zoom) / slider_zoom,
                     stretch_y=(sy if mode == "stretch" else zoom) / slider_zoom)
    return center_framing(shape, fitted, output_size)


def drag_framing(framing, shape, grip, dx, dy, *, stretch=False, crop=False,
                 output_size=DEFAULT_OUTPUT_SIZE):
    width, height = output_size
    if grip == "move":
        limit_x, limit_y = max(200, abs(framing.x)), max(200, abs(framing.y))
        return replace(framing, x=clamp(framing.x + dx / width * 200, -limit_x, limit_x),
                       y=clamp(framing.y + dy / height * 200, -limit_y, limit_y))

    bounds = frame_bounds(shape, framing, output_size)
    left, top, right, bottom = framing.crop
    if crop:
        minimum = 0.08
        if "w" in grip:
            left = clamp(left + dx / bounds.width, 0, 1 - right - minimum)
        if "e" in grip:
            right = clamp(right - dx / bounds.width, 0, 1 - left - minimum)
        if "n" in grip:
            top = clamp(top + dy / bounds.height, 0, 1 - bottom - minimum)
        if "s" in grip:
            bottom = clamp(bottom - dy / bounds.height, 0, 1 - top - minimum)
        return replace(framing, crop=(left, top, right, bottom))

    visible = visible_bounds(bounds, framing.crop)
    factor_x = 1 + (dx if "e" in grip else -dx) / visible.width if "e" in grip or "w" in grip else 1.0
    factor_y = 1 + (dy if "s" in grip else -dy) / visible.height if "s" in grip or "n" in grip else 1.0
    if stretch:
        updated = replace(
            framing,
            stretch_x=clamp(framing.stretch_x * factor_x, 0.08, max(4.0, framing.stretch_x)),
            stretch_y=clamp(framing.stretch_y * factor_y, 0.08, max(4.0, framing.stretch_y)),
        )
    else:
        weight_x = visible.width ** 2 if "e" in grip or "w" in grip else 0
        weight_y = visible.height ** 2 if "n" in grip or "s" in grip else 0
        factor = (factor_x * weight_x + factor_y * weight_y) / (weight_x + weight_y)
        updated = replace(framing, zoom=clamp(framing.zoom * factor, MIN_ZOOM, MAX_ZOOM))

    resized = visible_bounds(frame_bounds(shape, updated, output_size), updated.crop)
    if "w" in grip:
        shift_x = visible.right - resized.right
    elif "e" in grip:
        shift_x = visible.left - resized.left
    else:
        shift_x = (visible.left + visible.right - resized.left - resized.right) / 2
    if "n" in grip:
        shift_y = visible.bottom - resized.bottom
    elif "s" in grip:
        shift_y = visible.top - resized.top
    else:
        shift_y = (visible.top + visible.bottom - resized.top - resized.bottom) / 2
    return drag_framing(updated, shape, "move", shift_x, shift_y, output_size=output_size)


def snap_drag(framing, shape, grip, dx, dy, threshold, *, stretch=False, crop=False,
              output_size=DEFAULT_OUTPUT_SIZE):
    def drag(x, y):
        return drag_framing(framing, shape, grip, x, y, stretch=stretch, crop=crop, output_size=output_size)

    def edges(transform):
        bounds = visible_bounds(frame_bounds(shape, transform, output_size), transform.crop)
        return bounds.left, bounds.top, bounds.right, bounds.bottom

    moved = drag(dx, dy)
    if not threshold:
        return moved
    width, height = output_size
    positions = edges(moved)
    targets = (0, 0, width, height)
    corrections = [
        (target - position, side)
        for position, target, side in zip(positions, targets, "wnes")
        if (grip == "move" or side in grip) and abs(target - position) <= threshold
    ]
    if not corrections:
        return moved
    corrections.sort(key=lambda correction: abs(correction[0]))
    horizontal = next((delta for delta, side in corrections if side in "we"), 0)
    vertical = next((delta for delta, side in corrections if side in "ns"), 0)
    if grip == "move" or stretch or crop:
        return drag(dx + horizontal, dy + vertical)

    # Proportional scaling has only one degree of freedom. Snap to the closest reachable edge.
    original = edges(framing)
    span_x, span_y = original[2] - original[0], original[3] - original[1]
    direction_x = 1 if "e" in grip else -1 if "w" in grip else 0
    direction_y = 1 if "s" in grip else -1 if "n" in grip else 0
    for _, side in corrections:
        index = "wnes".index(side)
        delta = targets[index] - original[index]
        factor = delta / (span_x * direction_x if side in "we" else span_y * direction_y)
        candidate = drag(span_x * direction_x * factor, span_y * direction_y * factor)
        if abs(edges(candidate)[index] - targets[index]) < 0.01:
            return candidate
    return moved
