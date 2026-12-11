import tkinter as tk
from pathlib import Path
from tkinter import ttk


class ScrollArea(ttk.Frame):
    def __init__(self, parent, height=180, width=320):
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, width=width, height=height, background="#25262b", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.body = ttk.Frame(self.canvas, style="Card.TFrame")
        self.window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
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
    def __init__(self, parent, title, activate, open_file=None, remove=None):
        super().__init__(parent, style="Source.TFrame", padding=(1, 1, 5, 1))
        self.columnconfigure(1, weight=1)
        self.activity = "Off"
        self.indicator = ttk.Button(self, text="▶", width=4, style="Off.Source.TButton", command=activate)
        self.indicator.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, 7))
        name = ttk.Label(self, text=title, style="SourceTitle.TLabel")
        name.grid(row=0, column=1, sticky="w", pady=(5, 0))
        self.subtitle = ttk.Label(self, text="Локальная камера", style="SourceDetail.TLabel")
        self.subtitle.grid(row=1, column=1, sticky="w", pady=(0, 5))
        name.bind("<Double-Button-1>", lambda _event: activate())
        self.subtitle.bind("<Double-Button-1>", lambda _event: activate())
        if open_file is not None:
            ttk.Button(self, text="MP4…", style="Compact.TButton", command=open_file).grid(
                row=0, column=2, rowspan=2, padx=(0, 4)
            )
            ttk.Button(self, text="×", width=2, style="Compact.TButton", command=remove).grid(
                row=0, column=3, rowspan=2
            )

    def set_file(self, file):
        filename = Path(file).name
        self.subtitle.configure(text=(filename if len(filename) <= 23 else filename[:20] + "…")
                                if file else "Файл не выбран")
        self.indicator.state(["!disabled"] if file else ["disabled"])

    def set_activity(self, state):
        if self.activity == state:
            return
        self.activity = state
        icon = {"Off": "▶", "Loading": "…", "Active": "▶", "Paused": "Ⅱ", "Error": "!"}[state]
        self.indicator.configure(text=icon, style=f"{state}.Source.TButton")
