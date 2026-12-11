import tkinter as tk
from tkinter import ttk

from src.services.hotkeys import DEFAULT_KEYS, parse_hotkey
from src.services.preferences import INHERIT_LABEL, MODE_LABELS, Preferences, save_preferences
from src.ui.docks import ScrollArea

class SettingsWindow(tk.Toplevel):
    def __init__(self, root, preferences, on_close, slots=(0, 1, 2)):
        super().__init__(root)
        self.title("Настройки Video Switcher")
        self.transient(root)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda _event: self.cancel())
        self.on_close = on_close
        self.common_mode = tk.StringVar(value=MODE_LABELS[preferences.mode])
        self.overrides = list(preferences.overrides)
        self.override_modes = {
            slot: tk.StringVar(value=MODE_LABELS.get(self.overrides[slot], INHERIT_LABEL)
                               if slot < len(self.overrides) else INHERIT_LABEL)
            for slot in slots
        }
        actions = {"camera": "Выбрать веб-камеру"}
        actions.update({f"video{slot + 1}": f"Выбрать видео {slot + 1}" for slot in slots})
        actions.update(pause="Пауза / Продолжить MP4", stream="Запустить / Остановить трансляцию")
        self.shortcuts = {action: tk.StringVar(value=preferences.keys.get(action, "")) for action in actions}
        self.notice = tk.StringVar()

        layout = ttk.Frame(self, padding=16)
        layout.pack(fill="both", expand=True)
        tabs = ttk.Notebook(layout)
        tabs.pack(fill="both", expand=True)
        playback_list = ScrollArea(tabs, height=300, width=445)
        shortcuts_list = ScrollArea(tabs, height=300, width=445)
        tabs.add(playback_list, text="Воспроизведение MP4")
        tabs.add(shortcuts_list, text="Сочетания клавиш")
        playback = ttk.Frame(playback_list.body, padding=12, style="Card.TFrame")
        shortcuts = ttk.Frame(shortcuts_list.body, padding=12, style="Card.TFrame")
        playback.pack(fill="x")
        shortcuts.pack(fill="x")

        options = [("Общий режим", self.common_mode, tuple(MODE_LABELS.values()))]
        for slot, variable in self.override_modes.items():
            options.append((f"Видео {slot + 1}", variable, (INHERIT_LABEL, *MODE_LABELS.values())))
        for row, (label, variable, values) in enumerate(options):
            ttk.Label(playback, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=6)
            ttk.Combobox(playback, textvariable=variable, values=values, state="readonly", width=26).grid(
                row=row, column=1, sticky="ew", padx=(16, 0)
            )
        ttk.Label(playback, style="Output.TLabel", wraplength=410,
                  text="В режиме «Запоминать позицию» ролик при возврате продолжится с сохранённого кадра.").grid(
            row=len(options), column=0, columnspan=2, sticky="w", pady=(8, 0)
        )

        for row, (action, label) in enumerate(actions.items()):
            ttk.Label(shortcuts, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=4)
            ttk.Entry(shortcuts, textvariable=self.shortcuts[action], width=22).grid(
                row=row, column=1, padx=(14, 0), sticky="ew"
            )
        ttk.Label(shortcuts, style="Output.TLabel", wraplength=410,
                  text="Введите комбинацию, например Ctrl+Shift+F1. Пустое поле отключает сочетание.").grid(
            row=len(actions), column=0, columnspan=2, sticky="w", pady=8
        )
        ttk.Button(shortcuts, text="Восстановить сочетания", command=self.reset_keys).grid(
            row=len(actions) + 1, column=0, sticky="w")
        playback_list.follow(playback)
        shortcuts_list.follow(shortcuts)
        ttk.Label(layout, textvariable=self.notice, style="SettingsError.TLabel", wraplength=420).pack(
            fill="x", pady=(8, 2)
        )
        footer = ttk.Frame(layout)
        footer.pack(fill="x")
        ttk.Button(footer, text="Сохранить", command=self.save, style="Accent.TButton").pack(side="right")
        ttk.Button(footer, text="Отмена", command=self.cancel).pack(side="right", padx=(0, 6))
        self.grab_set()

    def reset_keys(self):
        for action, variable in self.shortcuts.items():
            variable.set(DEFAULT_KEYS.get(action, ""))

    def save(self):
        try:
            keys = {action: parse_hotkey(variable.get())[0] for action, variable in self.shortcuts.items()}
            assigned = [text for text in keys.values() if text]
            if len(set(assigned)) != len(assigned):
                raise ValueError("Одно сочетание назначено на несколько действий.")
            modes = {label: mode for mode, label in MODE_LABELS.items()}
            overrides = self.overrides.copy()
            for slot, variable in self.override_modes.items():
                if slot >= len(overrides):
                    overrides.extend(["inherit"] * (slot + 1 - len(overrides)))
                overrides[slot] = modes.get(variable.get(), "inherit")
            preferences = Preferences(modes[self.common_mode.get()], tuple(overrides), keys)
            save_preferences(preferences)
        except ValueError as error:
            self.notice.set(str(error))
            return
        except OSError:
            self.notice.set("Не удалось сохранить настройки Windows. Проверьте доступ к папке профиля.")
            return
        self.destroy()
        self.on_close(preferences)

    def cancel(self):
        self.destroy()
        self.on_close(None)
