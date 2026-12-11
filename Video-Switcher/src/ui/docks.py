import tkinter as tk
from pathlib import Path
from tkinter import ttk

from src.ui.theme import SURFACE


class ScrollArea(ttk.Frame):
    def __init__(self, parent, height=180, width=320):
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, width=width, height=height, background=SURFACE, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.body = ttk.Frame(self.canvas, style="Card.TFrame")
        self.window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, style="Dock.Vertical.TScrollbar")
        self.scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.bind("<Configure>", self.resize)
        self.body.bind("<Configure>", self.update_extent)
        self.bind_scroll(self.canvas)

    def resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        self.update_extent()

    def update_extent(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def bind_scroll(self, widget):
        widget.bind("<MouseWheel>", self.wheel, add="+")

    def wheel(self, event):
        self.canvas.yview_scroll(-max(1, abs(event.delta) // 120) if event.delta > 0 else
                                 max(1, abs(event.delta) // 120), "units")
        return "break"

    def follow(self, widget):
        self.bind_scroll(widget)
        for child in widget.winfo_children():
            self.follow(child)


class SourceRow(ttk.Frame):
    def __init__(self, parent, title, activate, open_file=None, remove=None, rename=None):
        super().__init__(parent, style="Source.TFrame", padding=(1, 1, 5, 1))
        self.columnconfigure(1, weight=1)
        self.activity = "Off"
        self.is_video = open_file is not None
        self.rename = rename
        self.editing_name = False
        self.full_title = title
        self.indicator = ttk.Button(self, text="▶", width=4, style="Off.Source.TButton", command=activate)
        self.indicator.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, 7))
        self.title = ttk.Label(self, text=title, style="SourceTitle.TLabel")
        self.title.grid(row=0, column=1, sticky="w", pady=(5, 0))
        self.subtitle = ttk.Label(self, text="Локальная камера", style="SourceDetail.TLabel")
        self.subtitle.grid(row=1, column=1, sticky="w", pady=(0, 5))
        if rename is None:
            self.title.bind("<Double-Button-1>", lambda _event: activate())
        else:
            self.set_title(title)
            self.title.configure(cursor="xterm")
            self.title.bind("<Button-1>", self.edit_name)
            self.title.bind("<Return>", self.edit_name)
            self.title.configure(takefocus=True)
            self.name_entry = ttk.Entry(self, width=15)
            self.name_entry.grid(row=0, column=1, sticky="ew", padx=(0, 4))
            self.name_entry.grid_remove()
            self.name_entry.bind("<Return>", self.commit_name)
            self.name_entry.bind("<FocusOut>", self.commit_name)
            self.name_entry.bind("<Escape>", self.cancel_name)
        self.subtitle.bind("<Double-Button-1>", lambda _event: activate())
        if open_file is not None:
            ttk.Button(self, text="MP4…", style="Compact.TButton", command=open_file).grid(
                row=0, column=2, rowspan=2, padx=(0, 4)
            )
            ttk.Button(self, text="×", width=2, style="Compact.TButton", command=remove).grid(
                row=0, column=3, rowspan=2
            )

    def set_title(self, title):
        self.full_title = title
        self.title.configure(text=title if len(title) <= 23 else title[:22] + "…")

    def edit_name(self, _event=None):
        self.editing_name = True
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, self.full_title)
        self.title.grid_remove()
        self.name_entry.grid()
        self.name_entry.focus_set()
        self.name_entry.selection_range(0, "end")
        return "break"

    def finish_name(self):
        self.editing_name = False
        self.name_entry.grid_remove()
        self.title.grid()

    def commit_name(self, _event=None):
        if self.editing_name:
            name = self.name_entry.get().strip()
            self.finish_name()
            self.rename(name)
        return "break"

    def cancel_name(self, _event=None):
        if self.editing_name:
            self.finish_name()
        return "break"

    def set_file(self, file):
        filename = Path(file).name
        self.subtitle.configure(text=(filename if len(filename) <= 23 else filename[:20] + "…")
                                if file else "Файл не выбран")
        self.indicator.state(["!disabled"] if file else ["disabled"])

    def set_activity(self, state):
        if self.activity == state:
            return
        self.activity = state
        icon = {"Off": "▶", "Loading": "…", "Active": "Ⅱ" if self.is_video else "▶", "Paused": "▶", "Error": "!"}[state]
        self.indicator.configure(text=icon, style=f"{state}.Source.TButton")
