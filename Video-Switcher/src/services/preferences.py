import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from src.services.hotkeys import DEFAULT_KEYS, parse_hotkey

MODE_LABELS = {"restart": "С начала", "resume": "Запоминать позицию"}
INHERIT_LABEL = "Как в общих настройках"


@dataclass
class Preferences:
    mode: str = "restart"
    overrides: tuple[str, ...] = ("inherit",) * 3
    keys: dict[str, str] = field(default_factory=DEFAULT_KEYS.copy)

    def restart(self, slot):
        override = self.overrides[slot] if slot < len(self.overrides) else "inherit"
        return (self.mode if override == "inherit" else override) == "restart"


def config_path():
    return Path(os.environ["LOCALAPPDATA"]) / "VideoSwitcher" / "settings.json"


def read_preferences():
    defaults = Preferences()
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        common, overrides, keys = data["mode"], data["overrides"], data["keys"]
        if common not in MODE_LABELS or not isinstance(overrides, list):
            return defaults
        if any(mode not in (*MODE_LABELS, "inherit") for mode in overrides):
            return defaults
        shortcuts = {action: parse_hotkey(keys.get(action, default))[0] for action, default in DEFAULT_KEYS.items()}
        for action, shortcut in keys.items():
            if action.startswith("video") and action[5:].isdecimal() and int(action[5:]) > 3:
                shortcuts[action] = parse_hotkey(shortcut)[0]
        assigned = [text for text in shortcuts.values() if text]
        if len(assigned) != len(set(assigned)):
            return defaults
        return Preferences(common, tuple(overrides), shortcuts)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return defaults


def save_preferences(preferences):
    data = {"mode": preferences.mode, "overrides": preferences.overrides, "keys": preferences.keys}
    write_json(config_path(), data)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
