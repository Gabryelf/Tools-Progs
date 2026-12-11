import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from src.core.framing import DEFAULT_OUTPUT_FORMAT, parse_output_ratio
from src.services.hotkeys import DEFAULT_KEYS, parse_hotkey

MODE_LABELS = {"restart": "С начала", "resume": "Запоминать позицию"}


@dataclass
class Preferences:
    mode: str = "restart"
    keys: dict[str, str] = field(default_factory=DEFAULT_KEYS.copy)
    output_format: str = DEFAULT_OUTPUT_FORMAT


def config_path():
    return Path(os.environ["LOCALAPPDATA"]) / "VideoSwitcher" / "settings.json"


def read_preferences():
    defaults = Preferences()
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        common, keys = data["mode"], data["keys"]
        if common not in MODE_LABELS or not isinstance(keys, dict):
            return defaults
        shortcuts = {action: parse_hotkey(keys.get(action, default))[0] for action, default in DEFAULT_KEYS.items()}
        for action, shortcut in keys.items():
            if action.startswith("video") and action[5:].isdecimal() and int(action[5:]) > 3:
                shortcuts[action] = parse_hotkey(shortcut)[0]
        assigned = [text for text in shortcuts.values() if text]
        if len(assigned) != len(set(assigned)):
            return defaults
        output_format = data.get("output_format", defaults.output_format)
        try:
            output_format = parse_output_ratio(output_format)[0] if isinstance(output_format, str) else defaults.output_format
        except ValueError:
            output_format = defaults.output_format
        return Preferences(common, shortcuts, output_format)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return defaults


def save_preferences(preferences):
    data = {"mode": preferences.mode, "keys": preferences.keys,
            "output_format": preferences.output_format}
    write_json(config_path(), data)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
