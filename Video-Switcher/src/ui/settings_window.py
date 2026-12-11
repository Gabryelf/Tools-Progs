import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from src.services.hotkeys import DEFAULT_KEYS, KEY_NAMES, parse_hotkey
from src.services.preferences import MODE_LABELS, save_preferences
from src.ui.docks import ScrollArea
from src.ui.theme import ACCENT, BACKGROUND, SURFACE, TEXT, dark_titlebar


class ShortcutField(ttk.Entry):
    def __init__(self, parent, value):
        self.display = tk.StringVar(value=value)
        super().__init__(parent, textvariable=self.display, state="readonly", width=25)
        self.value = value
        self.recording = False
        self.pressed = []
        self.bind("<Button-1>", self.start)
        self.bind("<KeyPress>", self.press)
        self.bind("<KeyRelease>", self.release)
        self.bind("<FocusOut>", self.finish)

    def start(self, _event):
        self.focus_set()
        self.recording = True
        self.pressed.clear()
        self.display.set("Нажмите клавиши…")
        return "break"

    def press(self, event):
        if not self.recording and event.keysym in ("Tab", "Escape"):
            return None
        name = KEY_NAMES.get(event.keycode)
        if name:
            if not self.recording:
                self.start(event)
            if name not in self.pressed:
                self.pressed.append(name)
            self.display.set("+".join(self.pressed) + "+")
        return "break"

    def release(self, event):
        if self.recording and KEY_NAMES.get(event.keycode) in self.pressed:
            self.finish()
            return "break"
        return None

    def finish(self, _event=None):
        value = parse_hotkey("+".join(self.pressed))[0] if self.pressed else self.value
        self.set(value)

    def set(self, value):
        self.recording = False
        self.pressed.clear()
        self.value = value
        self.display.set(value)


class SettingsWindow(tk.Toplevel):
    def __init__(self, root, preferences, on_close, slots):
        super().__init__(root, background=BACKGROUND)
        self.withdraw()
        self.title("Настройки Video Switcher")
        self.transient(root)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda _event: self.cancel())
        self.on_close = on_close
        self.preferences = preferences
        self.common_mode = tk.StringVar(value=MODE_LABELS[preferences.mode])
        self.notice = tk.StringVar()
        self.shortcuts = {}

        layout = ttk.Frame(self, padding=10)
        layout.pack(fill="both", expand=True)
        layout.columnconfigure(1, weight=1)
        layout.rowconfigure(0, weight=1)
        nav = tk.Listbox(layout, exportselection=False, width=19, height=2, relief="flat", borderwidth=0,
                         highlightthickness=0, bg=SURFACE, fg=TEXT, selectbackground=ACCENT,
                         selectforeground=TEXT, activestyle="none", font=("Segoe UI", 10))
        nav.grid(row=0, column=0, sticky="ns", padx=(0, 8))
        pages = ttk.Frame(layout, style="Card.TFrame", width=540, height=350)
        pages.grid(row=0, column=1, sticky="nsew")
        pages.grid_propagate(False)
        pages.columnconfigure(0, weight=1)
        pages.rowconfigure(0, weight=1)

        general = ttk.Frame(pages, padding=16, style="Card.TFrame")
        ttk.Label(general, text="Воспроизведение MP4", style="Section.TLabel").pack(anchor="w", pady=(0, 12))
        ttk.Label(general, text="Режим для всех видео", style="Card.TLabel").pack(anchor="w")
        ttk.Combobox(general, textvariable=self.common_mode, values=tuple(MODE_LABELS.values()),
                     state="readonly", width=28).pack(anchor="w", pady=(5, 0))

        shortcuts_list = ScrollArea(pages)
        shortcuts = ttk.Frame(shortcuts_list.body, padding=14, style="Card.TFrame")
        shortcuts.pack(fill="x")
        shortcuts.columnconfigure(0, weight=1)
        actions = {"cycle": "Следующий источник", "camera": "Переключиться на веб-камеру"}
        actions.update({f"video{slot + 1}": f"{title} / веб-камера" for slot, title in slots.items()})
        actions.update(pause="Пауза / Продолжить MP4", stream="Запустить / Остановить трансляцию")
        for row, (action, label) in enumerate(actions.items()):
            ttk.Label(shortcuts, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=4)
            field = ShortcutField(shortcuts, preferences.keys.get(action, ""))
            field.grid(row=row, column=1, sticky="ew", padx=(12, 4))
            ttk.Button(shortcuts, text="×", width=2, style="Compact.TButton",
                       command=lambda entry=field: entry.set("")).grid(row=row, column=2)
            self.shortcuts[action] = field
        ttk.Label(shortcuts, style="Output.TLabel", wraplength=460,
                  text="Нажмите на поле. Для сочетания удерживайте клавиши одновременно.").grid(
            row=len(actions), column=0, columnspan=3, sticky="w", pady=10
        )
        ttk.Button(shortcuts, text="Восстановить сочетания", command=self.reset_keys).grid(
            row=len(actions) + 1, column=0, columnspan=3, sticky="w")
        shortcuts_list.follow(shortcuts)

        sections = (("Общие", general), ("Горячие клавиши", shortcuts_list))
        for title, page in sections:
            nav.insert("end", title)
            page.grid(row=0, column=0, sticky="nsew")

        def select_page(_event=None):
            selection = nav.curselection()
            if selection:
                sections[selection[0]][1].tkraise()

        nav.bind("<<ListboxSelect>>", select_page)
        nav.selection_set(0)
        select_page()
        ttk.Label(layout, textvariable=self.notice, style="SettingsError.TLabel", wraplength=500).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(8, 2)
        )
        footer = ttk.Frame(layout)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Button(footer, text="Сохранить", command=self.save, style="Accent.TButton").pack(side="right")
        ttk.Button(footer, text="Отмена", command=self.cancel).pack(side="right", padx=(0, 6))

        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = root.winfo_rootx() + (root.winfo_width() - width) // 2
        y = root.winfo_rooty() + (root.winfo_height() - height) // 2
        self.geometry(f"{width}x{height}{x:+d}{y:+d}")
        self.deiconify()
        dark_titlebar(self)
        self.grab_set()
        self.focus_set()

    def reset_keys(self):
        for action, field in self.shortcuts.items():
            field.set(DEFAULT_KEYS.get(action, ""))

    def save(self):
        try:
            for field in self.shortcuts.values():
                field.finish()
            keys = {action: field.value for action, field in self.shortcuts.items()}
            assigned = [text for text in keys.values() if text]
            if len(set(assigned)) != len(assigned):
                raise ValueError("Одно сочетание назначено на несколько действий.")
            modes = {label: mode for mode, label in MODE_LABELS.items()}
            preferences = replace(self.preferences, mode=modes[self.common_mode.get()], keys=keys)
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
