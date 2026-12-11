import queue
import time
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, ttk

from src import VERSION
from src.core.framing import OUTPUT_SIZES, Framing, center_framing, clamp, fit_framing, parse_output_ratio
from src.core.video_engine import CAMERA, FPS, NO_SOURCE, Playback, Settings, VideoEngine
from src.services.hotkeys import GlobalHotkeys
from src.services.preferences import read_preferences, save_preferences
from src.services.workspace import read_workspace, save_workspace
from src.ui.controls import FramingControls, Transport
from src.ui.docks import ScrollArea, SourceRow
from src.ui.preview import Preview
from src.ui.settings_window import SettingsWindow

from src.ui.theme import ACCENT, ACCENT_HOVER, BACKGROUND, CONTROL, ERROR, HOVER, MUTED, SCREEN, SURFACE, TEXT, dark_titlebar


class VideoSwitcherApp:
    def __init__(self, root):
        self.root = root
        root.title(f"Video Switcher · {VERSION}")
        root.geometry("1230x770")
        root.minsize(1000, 675)
        root.configure(background=BACKGROUND)
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.preferences = read_preferences()
        self.output_ratio = tk.StringVar(value=self.preferences.output_format)
        self.output_size = parse_output_ratio(self.preferences.output_format)[1]
        self.ratio_status = tk.StringVar()
        self.hotkeys = GlobalHotkeys()
        self.settings_dialog = None
        self.stream = self.stream_count = 0
        self.stream_error = ""
        workspace = read_workspace()
        self.engine = VideoEngine(workspace.camera_id)
        self.paths = list(workspace.paths)
        self.video_names = list(workspace.names)
        self.playback = [Playback() for _ in self.paths]
        self.video_frames = list(workspace.videos)
        self.camera_frame = workspace.camera
        self.camera_id = tk.StringVar(value=workspace.camera_id)
        self.camera_choice = tk.StringVar()
        self.save_id = None
        self.workspace_status = tk.StringVar()
        self.hotkeys.configure(self.active_hotkeys())
        self.edit_enabled = tk.BooleanVar(value=True)
        self.source = tk.IntVar(value=CAMERA)
        self.status = tk.StringVar(value="Трансляция выключена")
        self.source_status = tk.StringVar(value="Веб-камера")
        self.tick_id = None

        self.configure_styles()
        self.build()
        self.controls.set_value(self.camera_frame)
        self.update_settings()
        self.tick()
        dark_titlebar(root)

    def configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background=SURFACE, foreground=TEXT)
        style.configure("TFrame", background=BACKGROUND)
        style.configure("Card.TFrame", background=SURFACE)
        style.configure("TLabel", background=BACKGROUND, foreground=TEXT)
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 13))
        style.configure("Section.TLabel", background=SURFACE, font=("Segoe UI Semibold", 11))
        style.configure("Card.TLabel", background=SURFACE)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Output.TLabel", background=SURFACE, foreground=MUTED)
        style.configure("Status.TLabel", background=SURFACE, foreground=TEXT)
        style.configure("Live.TLabel", background=SURFACE, foreground=ACCENT)
        style.configure("Error.TLabel", background=SURFACE, foreground=ERROR)
        style.configure("SettingsError.TLabel", background=BACKGROUND, foreground=ERROR)
        style.configure("TButton", background=CONTROL, bordercolor=CONTROL, lightcolor=CONTROL,
                        darkcolor=CONTROL, borderwidth=0, focusthickness=0, padding=(11, 7))
        style.map("TButton", background=[("disabled", SURFACE), ("pressed", BACKGROUND), ("active", HOVER)],
                  bordercolor=[("focus", ACCENT_HOVER)])
        style.configure("Compact.TButton", padding=(7, 4))
        style.configure("Source.TFrame", background=SURFACE)
        style.configure("SourceTitle.TLabel", background=SURFACE, font=("Segoe UI Semibold", 10))
        style.configure("SourceDetail.TLabel", background=SURFACE, foreground=MUTED, font=("Segoe UI", 9))
        indicators = {"Off": ("#41434b", TEXT), "Loading": ("#2c5082", TEXT),
                      "Active": ("#207650", "#ffffff"), "Paused": ("#8a651f", "#ffffff"),
                      "Error": ("#7b373c", "#ffffff")}
        for state, (background, foreground) in indicators.items():
            name = f"{state}.Source.TButton"
            style.configure(name, background=background, foreground=foreground, padding=(0, 2))
            style.map(name, background=[("disabled", SURFACE), ("active", background)])
        style.configure("Accent.TButton", background=ACCENT, foreground=TEXT, font=("Segoe UI Semibold", 10))
        style.map("Accent.TButton", background=[("disabled", CONTROL), ("active", ACCENT_HOVER)])
        style.configure("TRadiobutton", background=SURFACE, indicatorbackground=CONTROL, padding=(2, 4))
        style.configure("TCheckbutton", background=SURFACE, indicatorbackground=CONTROL, padding=2)
        for name in ("TRadiobutton", "TCheckbutton"):
            style.map(name, background=[("active", CONTROL)], indicatorcolor=[("selected", ACCENT)])
        style.configure("TEntry", background=CONTROL, fieldbackground=BACKGROUND, insertcolor=TEXT,
                        bordercolor=CONTROL, lightcolor=CONTROL, darkcolor=CONTROL, padding=4)
        style.map("TEntry", fieldbackground=[("readonly", BACKGROUND)], bordercolor=[("focus", ACCENT)])
        for name in ("TCombobox", "TMenubutton"):
            style.configure(name, background=CONTROL, fieldbackground=BACKGROUND, foreground=TEXT,
                            bordercolor=CONTROL, lightcolor=CONTROL, darkcolor=CONTROL,
                            arrowcolor=TEXT, padding=(8, 4))
            style.map(name, background=[("pressed", ACCENT), ("active", HOVER)],
                      fieldbackground=[("readonly", BACKGROUND)], bordercolor=[("focus", ACCENT)])
        self.root.option_add("*TCombobox*Listbox.background", SURFACE)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        style.layout("Dock.Vertical.TScrollbar", [
            ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                ("Vertical.Scrollbar.thumb", {"sticky": "ns"}),
            ]}),
        ])
        style.configure("Dock.Vertical.TScrollbar", background=CONTROL, troughcolor=SURFACE,
                        bordercolor=SURFACE, lightcolor=CONTROL, darkcolor=CONTROL, width=12, gripcount=0)
        style.map("Dock.Vertical.TScrollbar", background=[("pressed", ACCENT), ("active", HOVER)])

    def build(self):
        layout = ttk.Frame(self.root, padding=(8, 4, 8, 8))
        layout.pack(fill="both", expand=True)
        layout.columnconfigure(1, weight=1)
        layout.rowconfigure(1, weight=1)

        header = ttk.Frame(layout)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        ttk.Label(header, text="Video Switcher", style="Title.TLabel").pack(side="left", padx=4)
        ratio_box = ttk.Combobox(header, textvariable=self.output_ratio, values=tuple(OUTPUT_SIZES), width=7)
        ratio_box.pack(side="left", padx=(8, 4))
        self.ratio_box = ratio_box
        for event in ("<<ComboboxSelected>>", "<Return>", "<FocusOut>"):
            ratio_box.bind(event, self.apply_output_ratio)
        self.framing_info = ttk.Button(header, text="ⓘ", width=3, style="Compact.TButton", command=self.show_framing_help)
        self.framing_info.pack(side="left")
        ttk.Label(header, textvariable=self.ratio_status, style="SettingsError.TLabel").pack(side="left", padx=8)
        self.output_label = ttk.Label(header, style="Muted.TLabel")
        self.output_label.pack(side="right", padx=8)

        preview_card = ttk.Frame(layout, padding=7, style="Card.TFrame")
        preview_card.grid(row=1, column=1, sticky="nsew")
        preview_card.columnconfigure(0, weight=1)
        preview_card.rowconfigure(1, weight=1)
        ttk.Label(preview_card, text="Предпросмотр", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(preview_card, text="Рамка редактирования", variable=self.edit_enabled).grid(
            row=0, column=1, sticky="e"
        )
        self.canvas = Preview(preview_card, self.apply_preview_framing)
        self.canvas.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(5, 6))
        tools = ttk.Frame(preview_card, style="Card.TFrame")
        tools.grid(row=2, column=0, columnspan=2, sticky="ew")
        transform_button = ttk.Menubutton(tools, text="Трансформация")
        transform_button.pack(side="left")
        self.transforms = tk.Menu(transform_button, tearoff=False, background=CONTROL, foreground=TEXT,
                                  activebackground="#3d5f9a", activeforeground=TEXT)
        for label, mode, shortcut in (
            ("Вписать с сохранением пропорций", "fit", ""), ("Заполнить кадр", "cover", "Alt+A"),
            ("Подогнать под рамку", "stretch", "Shift+A"), ("По центру", "center", ""),
            ("Сбросить трансформацию", "reset", ""),
        ):
            self.transforms.add_command(label=label, accelerator=shortcut,
                                        command=lambda action=mode: self.apply_transform(action))
        transform_button.configure(menu=self.transforms)
        self.canvas.bind("<Button-3>", lambda event: self.transforms.tk_popup(event.x_root, event.y_root))
        for modifier, mode in (("Shift", "stretch"), ("Alt", "cover")):
            self.root.bind(f"<{modifier}-KeyPress>", lambda event, action=mode:
                           self.apply_transform(action)
                           if event.keycode == 65 and not isinstance(event.widget, ttk.Entry) else None)
        self.transport = Transport(preview_card, self.toggle_pause, self.step_frame, self.seek)
        self.transport.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(5, 0))

        sidebar = ttk.Frame(layout)
        sidebar.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(0, weight=1)
        sources = ttk.Frame(sidebar, padding=6, style="Card.TFrame")
        sources.grid(row=0, column=0, sticky="nsew")
        sources.columnconfigure(0, weight=1)
        sources.rowconfigure(1, weight=1)
        ttk.Label(sources, text="Источники", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 5))
        self.source_list = ScrollArea(sources, height=125, width=318)
        self.source_list.grid(row=1, column=0, sticky="nsew")
        self.source_list.body.columnconfigure(0, weight=1)
        self.source_rows = {}
        self.add_source_row(CAMERA)
        for slot, path in enumerate(self.paths):
            if path is not None:
                self.add_source_row(slot)
        ttk.Button(sources, text="+  Добавить видео", command=self.add_video).grid(
            row=2, column=0, sticky="ew", pady=(5, 0)
        )

        properties = ttk.Frame(sidebar, padding=6, style="Card.TFrame")
        properties.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(properties, text="Свойства источника", style="Section.TLabel").pack(anchor="w")
        ttk.Label(properties, textvariable=self.source_status, style="Output.TLabel", width=38).pack(anchor="w")
        self.controls = FramingControls(properties, True, self.framing_changed)
        self.controls.pack(fill="x")

        footer = ttk.Frame(layout, padding=(8, 5), style="Card.TFrame")
        footer.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        footer.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(footer, textvariable=self.status, style="Status.TLabel", wraplength=480)
        self.status_label.grid(row=0, column=0, sticky="w")
        ttk.Label(footer, text="Integrated Camera", style="Output.TLabel").grid(row=1, column=0, sticky="w")
        self.stream_button = ttk.Button(
            footer, text="Запустить трансляцию", style="Accent.TButton", command=self.toggle_stream
        )
        self.stream_button.grid(row=0, column=1, rowspan=2)
        ttk.Button(footer, text="Настройки", command=self.open_settings).grid(
            row=0, column=2, rowspan=2, padx=(6, 0)
        )
        ttk.Label(footer, textvariable=self.workspace_status, style="Error.TLabel", wraplength=480).grid(
            row=2, column=0, columnspan=3, sticky="w"
        )

    def apply_output_ratio(self, _event=None):
        try:
            ratio, size = parse_output_ratio(self.output_ratio.get())
            if ratio != self.preferences.output_format:
                updated = replace(self.preferences, output_format=ratio)
                save_preferences(updated)
                self.preferences, self.output_size = updated, size
                self.update_settings()
        except ValueError as error:
            self.ratio_status.set(str(error))
        except OSError:
            self.ratio_status.set("Не удалось сохранить соотношение сторон.")
        else:
            self.ratio_status.set("")
        self.output_ratio.set(self.preferences.output_format)

    def show_framing_help(self):
        if not hasattr(self, "framing_menu"):
            self.framing_menu = tk.Menu(self.framing_info, tearoff=False, background=CONTROL, disabledforeground=TEXT)
            for label in (
                "Уголок · изменить размер с сохранением пропорций",
                "Shift + перетаскивание · растянуть по ширине или высоте",
                "Alt + перетаскивание · обрезать край",
                "Ctrl + перетаскивание · отключить привязку",
                "Shift+A · сбросить обрезку и заполнить весь кадр",
            ):
                self.framing_menu.add_command(label=label, state="disabled")
        try:
            self.framing_menu.tk_popup(self.framing_info.winfo_rootx(),
                                      self.framing_info.winfo_rooty() + self.framing_info.winfo_height())
        finally:
            self.framing_menu.grab_release()

    def add_source_row(self, slot):
        body = self.source_list.body
        if slot == CAMERA:
            row = SourceRow(body, "Веб-камера", lambda: self.activate(CAMERA))
            row.subtitle.grid_remove()
            row.title.grid_configure(rowspan=2, pady=8)
            self.camera_button = ttk.Menubutton(row, text="Поиск камеры…", width=20)
            self.camera_button.grid(row=0, column=2, rowspan=2, sticky="e")
            self.camera_menu = tk.Menu(self.camera_button, tearoff=False, postcommand=self.refresh_camera_menu,
                                       background=CONTROL, foreground=TEXT,
                                       activebackground=ACCENT, activeforeground=TEXT, borderwidth=0)
            self.camera_button.configure(menu=self.camera_menu)
        else:
            row = SourceRow(body, self.video_title(slot), lambda: self.press_video(slot),
                            lambda: self.load_file(slot), lambda: self.remove_video(slot),
                            rename=lambda name: self.rename_video(slot, name))
            row.set_file(self.paths[slot])
        row.grid(row=slot + 1, column=0, sticky="ew", padx=(0, 3), pady=(0, 4))
        self.source_rows[slot] = row
        self.source_list.follow(row)

    def refresh_camera_menu(self):
        menu = self.camera_menu
        menu.delete(0, "end")
        cameras = self.engine.webcam.snapshot().devices
        if not cameras:
            menu.add_command(label="Веб-камеры не найдены", state="disabled")
        counts = {}
        for key, name in cameras:
            counts[name] = counts.get(name, 0) + 1
            label = name if counts[name] == 1 else f"{name} ({counts[name]})"
            menu.add_radiobutton(label=label, value=key, variable=self.camera_choice,
                                 command=self.choose_camera)

    def choose_camera(self):
        self.camera_id.set(self.camera_choice.get())
        self.activate(CAMERA)
        self.save_sources()

    def press_video(self, slot):
        if self.source.get() == slot and self.playing_result() is not None:
            self.toggle_pause()
        else:
            self.activate(slot)

    def video_title(self, slot):
        return self.video_names[slot] or f"Видео {slot + 1}"

    def rename_video(self, slot, name):
        if name == self.video_title(slot):
            return
        self.video_names[slot] = name
        self.source_rows[slot].set_title(self.video_title(slot))
        self.update_settings()
        self.save_sources()

    def add_video(self):
        slot = len(self.paths)
        self.paths.append("")
        self.video_names.append("")
        self.playback.append(Playback())
        self.video_frames.append(Framing())
        self.add_source_row(slot)
        self.update_settings()
        self.save_sources()
        self.root.after_idle(lambda: self.source_list.canvas.yview_moveto(1))

    def remove_video(self, slot):
        self.paths[slot] = None
        self.video_names[slot] = ""
        self.video_frames[slot] = Framing()
        self.playback[slot] = Playback()
        self.source_rows.pop(slot).destroy()
        if self.source.get() == slot:
            self.source.set(NO_SOURCE)
            self.select_source()
        else:
            self.update_settings()
        self.hotkeys.configure(self.active_hotkeys())
        self.save_sources()

    def load_file(self, slot):
        path = filedialog.askopenfilename(parent=self.root, title="Выберите видео", filetypes=[("Видео MP4", "*.mp4")])
        if not path:
            return
        if self.paths[slot] != path:
            self.playback[slot] = Playback()
            self.video_frames[slot] = Framing()
            if self.source.get() == slot:
                self.controls.set_value(self.video_frames[slot])
        self.paths[slot] = path
        self.source_rows[slot].set_file(path)
        self.update_settings()
        self.save_sources()

    def activate(self, slot):
        if slot == CAMERA or (slot < len(self.paths) and self.paths[slot]):
            self.source.set(slot)
            self.select_source()

    def select_source(self):
        source = self.source.get()
        if source != self.settings.source:
            self.transport.dragging = False
            previous = self.settings.source
            if previous >= 0:
                self.playback[previous] = replace(self.playback[previous], scrubbing=False)
            if source >= 0:
                self.controls.set_value(self.video_frames[source])
                self.playback[source] = replace(self.playback[source], paused=False)
            elif source == CAMERA:
                self.controls.set_value(self.camera_frame)
        if source == NO_SOURCE:
            self.controls.pack_forget()
        elif not self.controls.winfo_manager():
            self.controls.pack(fill="x")
        self.update_settings()

    def update_settings(self):
        self.settings = Settings(
            source=self.source.get(), paths=tuple(path or "" for path in self.paths), camera=self.camera_frame,
            videos=tuple(self.video_frames), preview=True, stream=self.stream,
            camera_id=self.camera_id.get(), output_size=self.output_size,
            playback=tuple(replace(state, restart=self.preferences.mode == "restart")
                           for state in self.playback),
        )
        self.engine.configure(self.settings)
        width, height = self.settings.output_size
        self.output_label.configure(text=f"Выходной кадр   {width} × {height}   ·   {FPS} кадр/с")
        source, path = self.settings.source_key
        filename = Path(path).name if source >= 0 else ""
        if len(filename) > 46:
            filename = filename[:42] + "…"
        if source == CAMERA:
            title = "Веб-камера"
        elif source == NO_SOURCE:
            title = "Источник не выбран"
        else:
            title = f"{self.video_title(source)}  ·  {filename}"
        self.source_status.set(title)

    def framing_changed(self):
        slot = self.source.get()
        if slot == CAMERA:
            self.camera_frame = self.controls.value()
        elif slot >= 0:
            self.video_frames[slot] = self.controls.value()
        self.update_settings()
        if self.save_id is not None:
            self.root.after_cancel(self.save_id)
        self.save_id = self.root.after(500, self.save_sources)

    def save_sources(self):
        if self.save_id is not None:
            self.root.after_cancel(self.save_id)
            self.save_id = None
        try:
            save_workspace(self.paths, self.camera_frame, self.video_frames, self.camera_id.get(), self.video_names)
            self.workspace_status.set("")
        except OSError:
            self.workspace_status.set("Не удалось сохранить список источников и кадрирование.")

    def active_hotkeys(self):
        return {action: shortcut for action, shortcut in self.preferences.keys.items()
                if not action.startswith("video") or
                (int(action[5:]) <= len(self.paths) and self.paths[int(action[5:]) - 1] is not None)}

    def apply_preview_framing(self, key, framing):
        if key == self.settings.source_key:
            self.controls.set_value(framing)
            self.framing_changed()

    def apply_transform(self, action):
        current = self.controls.value()
        result = self.engine.result()
        if self.source.get() == NO_SOURCE:
            return "break"
        if action == "reset":
            self.controls.reset()
        elif result.source_key == self.settings.source_key and result.shape:
            size = self.settings.output_size
            transform = (center_framing(result.shape, current, size) if action == "center"
                         else fit_framing(result.shape, current, action, size))
            self.apply_preview_framing(result.source_key, transform)
        return "break"

    def open_settings(self):
        if self.settings_dialog is not None:
            self.settings_dialog.lift()
            return
        self.hotkeys.configure({})
        slots = {slot: self.video_title(slot) for slot, path in enumerate(self.paths) if path is not None}
        self.settings_dialog = SettingsWindow(self.root, self.preferences, self.settings_closed, slots)

    def settings_closed(self, preferences):
        self.settings_dialog = None
        if preferences is not None:
            self.preferences = preferences
            self.update_settings()
        self.hotkeys.configure(self.active_hotkeys())

    def receive_hotkeys(self):
        while True:
            try:
                action = self.hotkeys.events.get_nowait()
            except queue.Empty:
                return
            if self.settings_dialog is not None or isinstance(self.root.focus_get(), ttk.Entry):
                continue
            if action == "stream":
                self.toggle_stream()
            elif action == "pause":
                self.toggle_pause()
            elif action == "camera":
                self.activate(CAMERA)
            elif action == "cycle":
                slots = [CAMERA, *(slot for slot, path in enumerate(self.paths) if path)]
                current = self.source.get()
                next_index = slots.index(current) + 1 if current in slots else 0
                self.activate(slots[next_index % len(slots)])
            elif action.startswith("video"):
                slot = int(action[5:]) - 1
                self.activate(CAMERA if self.source.get() == slot else slot)

    def playing_result(self):
        result = self.engine.result()
        if (self.settings.source >= 0 and result.source_key == self.settings.source_key
                and result.media_fps and result.frame is not None):
            return result
        return None

    def toggle_pause(self):
        if self.playing_result() is not None:
            slot = self.source.get()
            self.playback[slot] = replace(self.playback[slot], paused=not self.playback[slot].paused)
            self.update_settings()

    def seek(self, frame, pause=False, *, scrubbing=False):
        result = self.playing_result()
        if result is not None and result.total_frames > 1:
            slot = self.source.get()
            state = self.playback[slot]
            frame = clamp(frame, 0, result.total_frames - 1)
            if state.scrubbing and scrubbing and state.seek_frame == frame:
                return
            self.playback[slot] = replace(state, seek_id=state.seek_id + 1, seek_frame=frame,
                                          paused=pause or state.paused, scrubbing=scrubbing)
            self.transport.position.set(frame)
            self.update_settings()

    def step_frame(self, direction):
        result = self.playing_result()
        if result is not None:
            state = self.playback[self.source.get()]
            position = state.seek_frame if state.seek_id > result.seek_id else result.position
            self.seek(position + direction, pause=True)
        return "break"

    def toggle_stream(self):
        self.stream_error = ""
        if self.stream:
            self.stream = 0
        else:
            self.stream_count += 1
            self.stream = self.stream_count
        self.update_settings()

    def tick(self):
        self.receive_hotkeys()
        result = self.engine.result()
        if not self.engine.thread.is_alive():
            self.status.set("Захват остановлен из-за ошибки. Перезапустите приложение.")
            self.status_label.configure(style="Error.TLabel")
            self.stream_button.state(["disabled"])
            self.canvas.show(None, "Захват остановлен")
            self.transport.render(result, False, False, False)
            return
        if (self.stream and result.stream == self.stream and result.stream_error
                and result.output_size == self.settings.output_size):
            self.stream_error = result.stream_error
            self.stream = 0
            self.update_settings()
        streaming = bool(self.stream and result.stream == self.stream)
        if self.stream_error:
            status, style = self.stream_error, "Error.TLabel"
        elif streaming and result.stream_ready:
            status, style = "Трансляция активна", "Live.TLabel"
        elif streaming:
            status, style = "Ожидание захвата Integrated Camera…", "Status.TLabel"
        elif self.stream:
            status, style = "Подключение к Integrated Camera…", "Status.TLabel"
        else:
            status, style = "Трансляция выключена", "Status.TLabel"
        self.status.set(status)
        self.status_label.configure(style=style)
        self.stream_button.configure(text="Остановить трансляцию" if self.stream else "Запустить трансляцию")

        output_size = self.settings.output_size
        slot = self.settings.source
        matching_source = result.source_key == self.settings.source_key
        has_frame = matching_source and result.output_size == output_size and result.frame is not None
        if has_frame:
            framing = self.settings.camera if slot == CAMERA else self.settings.videos[slot]
            self.canvas.show(result.frame, "", result.shape, framing, self.edit_enabled.get(),
                             result.source_key, result.raw_frame, output_size=output_size)
        else:
            message = result.source_error if matching_source else ""
            if slot == NO_SOURCE:
                message = "Выберите источник."
            self.canvas.show(None, message or "Подключение к источнику…", output_size=output_size)

        if slot < 0:
            self.transport.grid_remove()
        else:
            self.transport.grid()
            playback = self.playback[slot]
            ready = has_frame and bool(result.media_fps)
            self.transport.render(result, ready, playback.paused, ready and playback.seek_id > result.seek_id)
        camera = self.engine.webcam.snapshot()
        devices = dict(camera.devices)
        selected = self.camera_id.get()
        if camera.requested_id == selected and camera.active_id:
            selected, name = camera.active_id, camera.name
        elif selected in devices:
            name = devices[selected]
        else:
            selected, name = next(iter(camera.devices), ("", "Веб-камера не найдена"))
        label = name if len(name) <= 23 else name[:22] + "…"
        if self.camera_choice.get() != selected:
            self.camera_choice.set(selected)
        if self.camera_button.cget("text") != label:
            self.camera_button.configure(text=label)

        for choice, row in self.source_rows.items():
            indicator = "Off"
            if choice == slot:
                if not has_frame:
                    indicator = "Error" if matching_source and result.source_error else "Loading"
                else:
                    indicator = "Paused" if slot >= 0 and self.playback[slot].paused else "Active"
            row.set_activity(indicator)
        self.tick_id = self.root.after(40, self.tick)

    def close(self):
        if self.tick_id is not None:
            self.root.after_cancel(self.tick_id)
        if self.save_id is not None:
            self.save_sources()
        self.engine.shutdown()
        self.hotkeys.close()
        self.root.withdraw()
        deadline = time.monotonic() + 2.0

        def finish():
            if (self.engine.thread.is_alive() or self.engine.webcam.thread.is_alive()) and time.monotonic() < deadline:
                self.root.after(30, finish)
            else:
                self.root.destroy()

        finish()
