import ctypes
import queue
import threading
from ctypes import wintypes

MODIFIERS = {"Alt": 0x1, "Ctrl": 0x2, "Shift": 0x4, "Win": 0x8}
KEYS = {character: ord(character) for character in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
KEYS.update({f"F{index}": 0x6F + index for index in range(1, 25)})
KEYS.update(Space=0x20, Left=0x25, Up=0x26, Right=0x27, Down=0x28, Home=0x24, End=0x23)
DEFAULT_KEYS = dict(zip(("camera", "video1", "video2", "video3", "pause", "stream"),
                        (f"Ctrl+Shift+F{i}" for i in range(1, 7))))


def parse_hotkey(text):
    if not text.strip():
        return "", 0, 0
    parts = [part.strip().casefold() for part in text.split("+")]
    keys = [name for name in KEYS if name.casefold() == parts[-1]]
    modifiers = [name for name in MODIFIERS if name.casefold() in parts[:-1]]
    if not keys or len(modifiers) != len(parts) - 1 or (not modifiers and not keys[0].startswith("F")):
        raise ValueError(f"Недопустимая комбинация «{text}». Пример: Ctrl+Shift+F1.")
    if keys[0] == "F12":
        raise ValueError("Windows резервирует F12. Выберите другую клавишу.")
    ordered = [name for name in ("Ctrl", "Alt", "Shift", "Win") if name in modifiers]
    return "+".join([*ordered, keys[0]]), sum(MODIFIERS[name] for name in modifiers), KEYS[keys[0]]


class GlobalHotkeys:
    """Keep window-independent hotkeys on their own Windows message queue."""

    def __init__(self):
        self.commands = queue.SimpleQueue()
        self.events = queue.SimpleQueue()
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()

    def configure(self, keys):
        self.commands.put(keys.copy())

    def close(self):
        self.commands.put(None)

    def _listen(self):
        user32 = ctypes.windll.user32
        registered = {}
        message = wintypes.MSG()
        wm_hotkey = 0x0312
        try:
            while True:
                try:
                    keys = self.commands.get(timeout=0.025)
                except queue.Empty:
                    keys = ...
                if keys is None:
                    return
                if keys is not ...:
                    for index in registered:
                        user32.UnregisterHotKey(None, index)
                    registered.clear()
                    while user32.PeekMessageW(ctypes.byref(message), None, wm_hotkey, wm_hotkey, 1):
                        pass
                    failures = []
                    for index, (action, text) in enumerate(keys.items(), 1):
                        display, modifiers, key = parse_hotkey(text)
                        if not key:
                            continue
                        if user32.RegisterHotKey(None, index, modifiers | 0x4000, key):
                            registered[index] = action
                        else:
                            failures.append(display)
                    self.events.put(("registration", failures))
                while user32.PeekMessageW(ctypes.byref(message), None, wm_hotkey, wm_hotkey, 1):
                    action = registered.get(message.wParam)
                    if action:
                        self.events.put(("action", action))
        finally:
            for index in registered:
                user32.UnregisterHotKey(None, index)
