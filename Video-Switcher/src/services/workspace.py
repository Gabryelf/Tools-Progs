import json
import math
from dataclasses import asdict, dataclass

from src.core.framing import Framing, MAX_ZOOM, MIN_ZOOM, clamp
from src.services.preferences import config_path, write_json


@dataclass(frozen=True)
class Workspace:
    paths: tuple[str | None, ...] = ("", "", "")
    camera: Framing = Framing(mirror=True)
    videos: tuple[Framing, ...] = (Framing(),) * 3
    camera_id: str = ""
    names: tuple[str, ...] = ("", "", "")


def read_framing(data):
    def number(key, default, low, high):
        value = float(data.get(key, default))
        if not math.isfinite(value):
            raise ValueError(key)
        return clamp(value, low, high)

    crop = tuple(float(part) for part in data.get("crop", (0.0,) * 4))
    if len(crop) != 4 or any(not 0 <= part <= 0.92 for part in crop):
        raise ValueError("crop")
    if crop[0] + crop[2] > 0.92001 or crop[1] + crop[3] > 0.92001:
        raise ValueError("crop")
    fill = data.get("fill")
    if not isinstance(fill, bool):
        fill = (crop == (0.0,) * 4 and float(data.get("zoom", 1)) == 1
                and all(float(data.get(key, 0)) == 0 for key in ("x", "y"))
                and all(float(data.get(key, 1)) == 1 for key in ("stretch_x", "stretch_y")))
    return Framing(
        number("zoom", 1.0, MIN_ZOOM, MAX_ZOOM), number("x", 0.0, -2000, 2000),
        number("y", 0.0, -2000, 2000), bool(data.get("mirror")), number("stretch_x", 1.0, 0.01, 100),
        number("stretch_y", 1.0, 0.01, 100), crop, fill,
    )


def read_workspace():
    try:
        data = json.loads(config_path().with_name("sources.json").read_text(encoding="utf-8"))
        paths = tuple(data["paths"])
        videos = tuple(read_framing(frame) for frame in data["videos"])
        if len(paths) != len(videos) or any(path is not None and not isinstance(path, str) for path in paths):
            return Workspace()
        camera_id = data.get("camera_id", "")
        saved_names = data.get("names", [])
        if not isinstance(saved_names, list):
            saved_names = []
        names = tuple(
            saved_names[index].strip() if index < len(saved_names) and isinstance(saved_names[index], str) else ""
            for index in range(len(paths))
        )
        return Workspace(paths, read_framing(data["camera"]), videos,
                         camera_id if isinstance(camera_id, str) else "", names)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return Workspace()


def save_workspace(paths, camera, videos, camera_id="", names=()):
    write_json(config_path().with_name("sources.json"), {
        "paths": paths, "names": names, "camera": asdict(camera), "camera_id": camera_id, "videos": [asdict(frame) for frame in videos],
    })
