import ctypes
import queue
import threading

MODIFIERS = {"Ctrl": (0xA2, 0xA3), "Alt": (0xA4, 0xA5), "Shift": (0xA0, 0xA1), "Win": (0x5B, 0x5C)}
KEYS = {character: ord(character) for character in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}
KEYS.update({f"F{index}": 0x6F + index for index in range(1, 25)})
KEYS.update({f"Num{index}": 0x60 + index for index in range(10)})
KEYS.update(
    Backspace=0x08, Tab=0x09, Enter=0x0D, Pause=0x13, CapsLock=0x14, Escape=0x1B,
    Space=0x20, PageUp=0x21, PageDown=0x22, End=0x23, Home=0x24, Left=0x25, Up=0x26,
    Right=0x27, Down=0x28, PrintScreen=0x2C, Insert=0x2D, Delete=0x2E, Menu=0x5D,
    NumMul=0x6A, NumAdd=0x6B, NumSub=0x6D, NumDecimal=0x6E, NumDiv=0x6F,
    NumLock=0x90, ScrollLock=0x91, Semicolon=0xBA, Equals=0xBB, Comma=0xBC, Minus=0xBD,
    Period=0xBE, Slash=0xBF, Backtick=0xC0, LeftBracket=0xDB, Backslash=0xDC,
    RightBracket=0xDD, Quote=0xDE, OEM102=0xE2,
)
KEY_NAMES = {code: name for name, code in KEYS.items()}
KEY_NAMES.update({code: name for name, codes in MODIFIERS.items() for code in codes})
KEY_NAMES.update({0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt"})
HOTKEY_NAMES = {name.casefold(): name for name in (*MODIFIERS, *KEYS)}
DEFAULT_KEYS = dict(zip(("camera", "video1", "video2", "video3", "pause", "stream", "cycle"),
                        (f"Ctrl+Shift+F{i}" for i in range(1, 8))))


def parse_hotkey(text):
    if not text.strip():
        return "", frozenset()
    parts = [HOTKEY_NAMES.get(part.strip().casefold()) for part in text.split("+")]
    if None in parts or len(set(parts)) != len(parts):
        raise ValueError(f"Недопустимое сочетание «{text}».")
    ordered = [name for name in MODIFIERS if name in parts]
    ordered.extend(sorted(name for name in parts if name in KEYS))
    return "+".join(ordered), frozenset(parts)


class HotkeyMatcher:
    """Fire once on release so a longer chord can extend an already held key."""

    def __init__(self, bindings, held):
        self.bindings = bindings
        self.held = held
        self.pending = set()

    def update(self, held):
        pressed, released = held - self.held, self.held - held
        self.held = held
        new = {chord for chord in self.bindings if pressed & chord and chord <= held
               and (held & MODIFIERS.keys()) == (chord & MODIFIERS.keys())}
        pending = self.pending | new
        pending = {chord for chord in pending if not ((held & MODIFIERS.keys()) - chord)
                   and not any(chord < other for other in new)}
        fired = [self.bindings[chord] for chord in self.bindings if chord in pending and chord & released]
        self.pending = {chord for chord in pending if chord <= held}
        return fired


class GlobalHotkeys:
    """Poll the bound keys and modifier state without intercepting typing in other apps."""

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
        key_state = ctypes.windll.user32.GetAsyncKeyState
        key_state.argtypes = (ctypes.c_int,)
        key_state.restype = ctypes.c_short
        watched = {}
        matcher = HotkeyMatcher({}, set())

        def held():
            return {name for name, codes in watched.items() if any(key_state(code) & 0x8000 for code in codes)}

        while True:
            try:
                keys = self.commands.get(timeout=0.012)
            except queue.Empty:
                keys = ...
            if keys is None:
                return
            if keys is not ...:
                bindings = {}
                watched = {}
                for action, text in keys.items():
                    _, chord = parse_hotkey(text)
                    if chord:
                        bindings[chord] = action
                        watched.update({name: (KEYS[name],) for name in chord if name in KEYS})
                if bindings:
                    watched.update(MODIFIERS)
                matcher = HotkeyMatcher(bindings, held())
            for action in matcher.update(held()):
                self.events.put(action)
