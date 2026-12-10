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
        self.root.title("Video Switcher for OBS/Webcam")
        self.root.geometry("450x300")
        self.root.resizable(False, False)

        # Переменные состояния
        self.video_paths = [None, None, None]  # Пути к 3 видео
        self.captures = [None, None, None]     # Объекты VideoCapture для видео
        self.camera_cap = None                 # Объект для веб-камеры
        self.current_source = "camera"         # Текущий источник: "video1", "video2", "video3", "camera"
        self.running = False
        self.thread = None
        self.cam = None                        # Виртуальная камера

        # --- Интерфейс ---
        tk.Label(root, text="Управление источниками видео", font=("Arial", 12, "bold")).pack(pady=10)

        # Кнопки загрузки видео
        frame_load = tk.Frame(root)
        frame_load.pack(pady=5)
        for i in range(3):
            btn = tk.Button(frame_load, text=f"Загрузить видео {i+1}", command=lambda idx=i: self.load_video(idx), width=18)
            btn.grid(row=0, column=i, padx=5)

        # Кнопки переключения
        frame_switch = tk.Frame(root)
        frame_switch.pack(pady=20)
        tk.Button(frame_switch, text="▶ Видео 1", command=lambda: self.switch_source("video1"), width=12, bg="#e1f5fe").grid(row=0, column=0, padx=5, pady=5)
        tk.Button(frame_switch, text="▶ Видео 2", command=lambda: self.switch_source("video2"), width=12, bg="#e1f5fe").grid(row=0, column=1, padx=5, pady=5)
        tk.Button(frame_switch, text="▶ Видео 3", command=lambda: self.switch_source("video3"), width=12, bg="#e1f5fe").grid(row=0, column=2, padx=5, pady=5)
        tk.Button(frame_switch, text="📷 Веб-камера", command=lambda: self.switch_source("camera"), width=36, bg="#c8e6c9").grid(row=1, column=0, columnspan=3, pady=10)

        # Статус
        self.status_label = tk.Label(root, text="Статус: Ожидание запуска", fg="gray")
        self.status_label.pack(pady=5)

        # Кнопка Старт/Стоп
        self.start_btn = tk.Button(root, text="Запустить трансляцию", command=self.toggle_stream, bg="#ffccbc", width=25)
        self.start_btn.pack(pady=5)

        # Обработка закрытия окна
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def load_video(self, idx):
        path = filedialog.askopenfilename(filetypes=[("MP4 files", "*.mp4")])
        if path:
            self.video_paths[idx] = path
            self.status_label.config(text=f"Видео {idx+1} загружено: {path.split('/')[-1]}", fg="blue")

    def switch_source(self, source):
        if self.running:
            self.current_source = source
            self.status_label.config(text=f"Активный источник: {source}", fg="green")
        else:
            messagebox.showwarning("Внимание", "Сначала запустите трансляцию!")

    def start_stream(self):
        # Инициализация виртуальной камеры
        try:
            self.cam = pyvirtualcam.Camera(width=640, height=480, fps=30, fmt=pyvirtualcam.PixelFormat.BGR)
            print(f"Виртуальная камера: {self.cam.device}")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось создать виртуальную камеру.\nУбедитесь, что установлен драйвер Unity Capture или OBS.\nОшибка: {e}")
            return

        # Инициализация веб-камеры
        self.camera_cap = cv2.VideoCapture(0)
        if not self.camera_cap.isOpened():
            messagebox.showerror("Ошибка", "Веб-камера не найдена!")
            self.cam.close()
            return

        # Инициализация видеофайлов
        for i, path in enumerate(self.video_paths):
            if path:
                self.captures[i] = cv2.VideoCapture(path)

        self.running = True
        self.start_btn.config(text="Остановить трансляцию", bg="#ff8a65")
        self.status_label.config(text="Трансляция запущена. Выберите источник.", fg="green")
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

            # Выбор источника
            if self.current_source == "camera":
                ret, frame = self.camera_cap.read()
            else:
                idx = int(self.current_source[-1]) - 1
                cap = self.captures[idx]
                if cap is None or not cap.isOpened():
                    # Если видео не загружено, показываем заглушку
                    frame = np.zeros((480, 640, 3), dtype=np.uint8)
                    cv2.putText(frame, f"Video {idx+1} not loaded", (150, 240), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
                else:
                    ret, frame = cap.read()
                    if not ret:
                        # Если видео закончилось, зацикливаем
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ret, frame = cap.read()

            if frame is not None:
                # Приводим к нужному размеру (640x480)
                frame = cv2.resize(frame, (640, 480))
                # Отправляем в виртуальную камеру
                self.cam.send(frame)

            # Небольшая задержка, чтобы не грузить CPU на 100%
            time.sleep(1/30)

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
