import tkinter as tk
from tkinter import filedialog, messagebox
import cv2
import numpy as np
import pyvirtualcam
import threading
import time


class VideoSwitcherApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Video Switcher PRO")
        self.root.geometry("500x520")
        self.root.resizable(False, False)

        # Переменные состояния
        self.video_paths = [None, None, None]
        self.captures = [None, None, None]
        self.camera_cap = None
        self.current_source = "camera"
        self.running = False
        self.thread = None
        self.cam = None

        # Настройки трансформации
        self.mirror_video = tk.BooleanVar(value=False)  # Зеркалить видео
        self.mirror_camera = tk.BooleanVar(value=True)  # Зеркалить камеру (по умолчанию да)

        self.zoom_var = tk.DoubleVar(value=1.0)  # 0.5 - 2.0
        self.offset_x_var = tk.IntVar(value=0)  # -100 - 100
        self.offset_y_var = tk.IntVar(value=0)  # -100 - 100

        # --- Интерфейс ---
        tk.Label(root, text="Управление источниками", font=("Arial", 12, "bold")).pack(pady=5)

        # Загрузка видео
        frame_load = tk.Frame(root)
        frame_load.pack(pady=5)
        for i in range(3):
            btn = tk.Button(frame_load, text=f"Загрузить видео {i + 1}", command=lambda idx=i: self.load_video(idx),
                            width=16)
            btn.grid(row=0, column=i, padx=5)

        # Переключение
        frame_switch = tk.Frame(root)
        frame_switch.pack(pady=10)
        tk.Button(frame_switch, text="▶ Видео 1", command=lambda: self.switch_source("video1"), width=12,
                  bg="#e1f5fe").grid(row=0, column=0, padx=5, pady=5)
        tk.Button(frame_switch, text="▶ Видео 2", command=lambda: self.switch_source("video2"), width=12,
                  bg="#e1f5fe").grid(row=0, column=1, padx=5, pady=5)
        tk.Button(frame_switch, text="▶ Видео 3", command=lambda: self.switch_source("video3"), width=12,
                  bg="#e1f5fe").grid(row=0, column=2, padx=5, pady=5)
        tk.Button(frame_switch, text="📷 Веб-камера", command=lambda: self.switch_source("camera"), width=40,
                  bg="#c8e6c9").grid(row=1, column=0, columnspan=3, pady=5)

        # Настройки трансформации
        tk.Label(root, text="Настройки кадра (для подгонки под окно)", font=("Arial", 10, "bold")).pack(pady=5)

        frame_transform = tk.Frame(root)
        frame_transform.pack(pady=5)

        # Масштаб
        tk.Label(frame_transform, text="Масштаб:").grid(row=0, column=0, sticky="e")
        tk.Scale(frame_transform, from_=0.5, to=2.0, resolution=0.05, orient=tk.HORIZONTAL,
                 variable=self.zoom_var, length=200).grid(row=0, column=1, columnspan=2, padx=5)

        # Сдвиг X
        tk.Label(frame_transform, text="Сдвиг X:").grid(row=1, column=0, sticky="e")
        tk.Scale(frame_transform, from_=-100, to=100, orient=tk.HORIZONTAL,
                 variable=self.offset_x_var, length=200).grid(row=1, column=1, columnspan=2, padx=5)

        # Сдвиг Y
        tk.Label(frame_transform, text="Сдвиг Y:").grid(row=2, column=0, sticky="e")
        tk.Scale(frame_transform, from_=-100, to=100, orient=tk.HORIZONTAL,
                 variable=self.offset_y_var, length=200).grid(row=2, column=1, columnspan=2, padx=5)

        # Чекбоксы зеркалирования
        frame_mirror = tk.Frame(root)
        frame_mirror.pack(pady=5)
        tk.Checkbutton(frame_mirror, text="Зеркалить видео", variable=self.mirror_video).pack(side=tk.LEFT, padx=10)
        tk.Checkbutton(frame_mirror, text="Зеркалить камеру", variable=self.mirror_camera).pack(side=tk.LEFT, padx=10)

        # Кнопка сброса
        tk.Button(root, text="Сбросить настройки кадра", command=self.reset_transform, bg="#fff9c4").pack(pady=5)

        # Статус и Старт
        self.status_label = tk.Label(root, text="Статус: Ожидание запуска", fg="gray")
        self.status_label.pack(pady=5)

        self.start_btn = tk.Button(root, text="Запустить трансляцию", command=self.toggle_stream, bg = "#ffccbc", width = 25)
        self.start_btn.pack(pady=5)

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def load_video(self, idx):
        path = filedialog.askopenfilename(filetypes=[("MP4 files", "*.mp4")])
        if path:
            self.video_paths[idx] = path
            self.status_label.config(text=f"Видео {idx + 1} загружено", fg="blue")

    def switch_source(self, source):
        if self.running:
            self.current_source = source
            self.status_label.config(text=f"Активный источник: {source}", fg="green")
        else:
            messagebox.showwarning("Внимание", "Сначала запустите трансляцию!")

    def reset_transform(self):
        self.zoom_var.set(1.0)
        self.offset_x_var.set(0)
        self.offset_y_var.set(0)

    def apply_transform(self, frame, is_camera=False):
        h, w = frame.shape[:2]

        # 1. Зеркалирование
        if is_camera and self.mirror_camera.get():
            frame = cv2.flip(frame, 1)
        elif not is_camera and self.mirror_video.get():
            frame = cv2.flip(frame, 1)

        # 2. Масштабирование
        zoom = self.zoom_var.get()
        if zoom != 1.0:
            new_w, new_h = int(w * zoom), int(h * zoom)
            frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

        # 3. Сдвиг (обрезка/дополнение до 640x480)
        target_w, target_h = 640, 480
        canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)

        offset_x = int(self.offset_x_var.get())
        offset_y = int(self.offset_y_var.get())

        # Вычисляем координаты для вставки отмасштабированного кадра на холст
        h_new, w_new = frame.shape[:2]
        center_x = target_w // 2 + offset_x
        center_y = target_h // 2 + offset_y

        x1 = center_x - w_new // 2
        y1 = center_y - h_new // 2
        x2 = x1 + w_new
        y2 = y1 + h_new

        # Обрезаем то, что выходит за границы холста
        src_x1 = max(0, -x1)
        src_y1 = max(0, -y1)
        src_x2 = w_new - max(0, x2 - target_w)
        src_y2 = h_new - max(0, y2 - target_h)

        dst_x1 = max(0, x1)
        dst_y1 = max(0, y1)
        dst_x2 = min(target_w, x2)
        dst_y2 = min(target_h, y2)

        if src_x2 > src_x1 and src_y2 > src_y1:
            canvas[dst_y1:dst_y2, dst_x1:dst_x2] = frame[src_y1:src_y2, src_x1:src_x2]

        return canvas

    def start_stream(self):
        try:
            self.cam = pyvirtualcam.Camera(width=640, height=480, fps=30, fmt=pyvirtualcam.PixelFormat.BGR)
            print(f"Виртуальная камера: {self.cam.device}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось создать виртуальную камеру.\nОшибка: {e}")
            return

        self.camera_cap = cv2.VideoCapture(0)
        if not self.camera_cap.isOpened():
            messagebox.showerror("Ошибка", "Веб-камера не найдена!")
            self.cam.close()
            return

        for i, path in enumerate(self.video_paths):
            if path:
                self.captures[i] = cv2.VideoCapture(path)

        self.running = True
        self.start_btn.config(text="Остановить трансляцию", bg="#ff8a65")
        self.status_label.config(text="Трансляция запущена", fg="green")
        self.thread = threading.Thread(target=self.stream_loop, daemon=True)
        self.thread.start()

    def stop_stream(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=1)
        if self.cam:
            self.cam.close()
            self.cam = None
        if self.camera_cap:
            self.camera_cap.release()
            self.camera_cap = None
        for cap in self.captures:
            if cap:
                cap.release()
        self.captures = [None, None, None]
        self.start_btn.config(text="Запустить трансляцию", bg="#ffccbc")
        self.status_label.config(text="Трансляция остановлена", fg="gray")

    def stream_loop(self):
         while self.running:
            frame = None
            is_camera = False

            if self.current_source == "camera":
                ret, frame = self.camera_cap.read()
                is_camera = True
            else:
                idx = int(self.current_source[-1]) - 1
                cap = self.captures[idx]
                if cap is None or not cap.isOpened():
                    frame = np.zeros((480, 640, 3), dtype=np.uint8)
                    cv2.putText(frame, f"Video {idx + 1} not loaded", (150, 240),
                                cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
                else:
                    ret, frame = cap.read()
                    if not ret:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ret, frame = cap.read()

            if frame is not None:
                frame = cv2.resize(frame, (640, 480))
                frame = self.apply_transform(frame, is_camera)
                self.cam.send(frame)

            time.sleep(1 / 30)

    def toggle_stream(self):
        if self.running:
            self.stop_stream()
        else:
            self.start_stream()

    def on_closing(self):
        if self.running:
            self.stop_stream()
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = VideoSwitcherApp(root)
    root.mainloop()
