import ctypes
from ctypes import wintypes

BACKGROUND = "#1d1f26"
SURFACE = "#272a33"
CONTROL = "#3c404d"
HOVER = "#464b59"
TEXT = "#ffffff"
MUTED = "#b4b4b4"
ACCENT = "#284cb8"
ACCENT_HOVER = "#476bd7"
ERROR = "#ffad9f"
SCREEN = "#13141a"


def dark_titlebar(window):
    window.update_idletasks()
    user32 = ctypes.windll.user32
    get_ancestor = user32.GetAncestor
    get_ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    get_ancestor.restype = wintypes.HWND
    hwnd = get_ancestor(window.winfo_id(), 2)
    if hwnd:
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        dark = ctypes.c_int(1)
        status = set_attribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        if status:
            status = set_attribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
        if not status:
            # Windows 10 needs a non-client redraw after changing this attribute.
            active_window = user32.GetActiveWindow
            active_window.restype = wintypes.HWND
            send_message = user32.SendMessageW
            send_message.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            send_message.restype = wintypes.LPARAM
            send_message(hwnd, 0x0086, active_window() == hwnd, 0)
