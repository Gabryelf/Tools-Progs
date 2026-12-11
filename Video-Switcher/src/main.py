import ctypes
import logging
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

from src.ui.main_window import VideoSwitcherApp


def set_window_icons(window, icon):
    user32 = ctypes.windll.user32
    ancestor = user32.GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    load_image = user32.LoadImageW
    load_image.argtypes = (wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT)
    load_image.restype = wintypes.HANDLE
    send = user32.SendMessageW
    send.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    send.restype = wintypes.LPARAM
    hwnd = ancestor(window.winfo_id(), 2)
    handles = []
    for icon_type, (metric_x, metric_y) in enumerate(((49, 50), (11, 12))):
        handle = load_image(None, str(icon), 1, user32.GetSystemMetrics(metric_x),
                            user32.GetSystemMetrics(metric_y), 0x10)
        if handle:
            send(hwnd, 0x80, icon_type, handle)
            handles.append(handle)
    return handles


def main():
    logging.basicConfig(level=logging.INFO)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Gabryelf.VideoSwitcher")
    window = tk.Tk()
    icon = Path(__file__).with_name("assets") / "VideoSwitcher.ico"
    window.iconbitmap(default=str(icon))
    VideoSwitcherApp(window)
    icons = set_window_icons(window, icon)
    try:
        window.mainloop()
    finally:
        destroy_icon = ctypes.windll.user32.DestroyIcon
        destroy_icon.argtypes = (wintypes.HICON,)
        for handle in icons:
            destroy_icon(handle)


if __name__ == "__main__":
    main()
