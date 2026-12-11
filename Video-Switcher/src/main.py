import logging
import tkinter as tk

from src.ui.main_window import VideoSwitcherApp


def main():
    logging.basicConfig(level=logging.INFO)
    window = tk.Tk()
    VideoSwitcherApp(window)
    window.mainloop()


if __name__ == "__main__":
    main()
