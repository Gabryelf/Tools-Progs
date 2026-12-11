import logging
import math
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np
import pyvirtualcam
from cv2_enumerate_cameras import enumerate_cameras

from src.core.framing import HEIGHT, WIDTH, Framing, frame_output

FPS = 30
UNITY_DEVICE = "Unity Video Capture"
NO_SOURCE, CAMERA, VIDEO_SLOTS = -2, -1, 3
RETRY_SECONDS = 1.0
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Playback:
    restart: bool = True
    paused: bool = False
    seek_id: int = 0
    seek_frame: int = 0


@dataclass(frozen=True)
class Settings:
    source: int = CAMERA
    paths: tuple[str, ...] = ("",) * VIDEO_SLOTS
    camera: Framing = Framing(mirror=True)
    videos: tuple[Framing, ...] = (Framing(),) * VIDEO_SLOTS
    preview: bool = False
    stream: int = 0
    playback: tuple[Playback, ...] = (Playback(),) * VIDEO_SLOTS

    @property
    def source_key(self):
        return (self.source, "" if self.source < 0 else self.paths[self.source])


@dataclass(frozen=True, eq=False)
class Result:
    source_key: tuple[int, str] = (CAMERA, "")
    frame: np.ndarray | None = None
    source_error: str = ""
    stream: int = 0
    stream_error: str = ""
    shape: tuple[int, ...] = ()
    position: int = 0
    total_frames: int = 0
    media_fps: float = 0.0
    seek_id: int = 0
    raw_frame: np.ndarray | None = None


def open_webcam():
    devices_found = False
    for backend in (cv2.CAP_MSMF, cv2.CAP_DSHOW):
        for device in enumerate_cameras(backend):
            name, path = device.name.casefold(), (device.path or "").casefold()
            if (
                "virtual camera" in name
                or "unity video capture" in name
                or path.startswith("@device:sw:")
            ):
                continue
            devices_found = True
            capture = cv2.VideoCapture(device.index, device.backend)
            try:
                if capture.isOpened():
                    ok, frame = capture.read()
                    if ok and frame is not None:
                        return capture, frame
            except cv2.error:
                LOG.debug("Could not read webcam %s via %s", device.name, backend, exc_info=True)
            capture.release()
    if devices_found:
        raise RuntimeError("Веб-камера занята или Windows запретила доступ к ней.")
    raise RuntimeError("Веб-камера не найдена. Проверьте подключение и доступ в Windows.")


class VideoFile:
    def __init__(self, path, bookmark=(0, 0)):
        self.capture = cv2.VideoCapture(path)
        if not self.capture.isOpened():
            self.capture.release()
            raise RuntimeError("Не удалось открыть MP4. Проверьте файл и его формат.")
        fps = self.capture.get(cv2.CAP_PROP_FPS)
        self.fps = fps if math.isfinite(fps) and 1 <= fps <= 240 else FPS
        total = self.capture.get(cv2.CAP_PROP_FRAME_COUNT)
        self.total_frames = int(total) if math.isfinite(total) and total > 0 else 0
        self.position, self.seek_id = bookmark
        self.period = 1 / self.fps
        self.frame = None
        self.deadline = 0.0

    def seek(self, frame_index, now):
        if self.total_frames:
            frame_index = min(frame_index, self.total_frames - 1)
        if frame_index != self.position or self.frame is None:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
            self.decode()
        self.deadline = now + self.period
        return self.frame

    def read(self, now, playback, activated):
        if playback.seek_id != self.seek_id:
            frame = self.seek(playback.seek_frame, now)
            self.seek_id = playback.seek_id
            return frame
        if activated or self.frame is None:
            return self.seek(0 if playback.restart else self.position, now)
        if playback.paused:
            self.deadline = now + self.period
            return self.frame
        if now < self.deadline:
            return self.frame
        steps = min(8, 1 + int((now - self.deadline) / self.period))
        for _ in range(steps - 1):
            if not self.capture.grab():
                self.capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
        self.decode()
        self.deadline = max(self.deadline + steps * self.period, now + self.period / 2)
        return self.frame

    def decode(self):
        ok, frame = self.capture.read()
        if not ok:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self.capture.read()
        if not ok:
            raise RuntimeError("Не удалось прочитать кадры MP4.")
        self.position = max(0, int(self.capture.get(cv2.CAP_PROP_POS_FRAMES)) - 1)
        self.frame = frame

    def close(self):
        self.capture.release()


class VideoEngine:
    """The worker owns the capture devices and all calls to pyvirtualcam."""

    def __init__(self):
        self._lock = threading.Lock()
        self._settings = Settings()
        self._result = Result()
        self._quit = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def configure(self, settings):
        with self._lock:
            self._settings = settings

    def result(self):
        with self._lock:
            return self._result

    def shutdown(self):
        self._quit.set()

    def _run(self):
        webcam = virtual = None
        files = {}
        bookmarks = {}
        previous_key = None
        last_stream = 0
        stream_error = source_error = ""
        retry_at = 0.0
        blank = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
        previous_frame = previous_framing = rendered = None

        try:
            while not self._quit.is_set():
                started = time.monotonic()
                with self._lock:
                    settings = self._settings
                key = settings.source_key

                if last_stream != settings.stream:
                    if virtual is not None:
                        virtual.close()
                        virtual = None
                    last_stream = settings.stream
                    stream_error = ""
                    if last_stream:
                        try:
                            virtual = pyvirtualcam.Camera(
                                width=WIDTH, height=HEIGHT, fps=FPS, backend="unitycapture",
                                device=UNITY_DEVICE, fmt=pyvirtualcam.PixelFormat.BGR,
                            )
                        except (RuntimeError, ValueError, OSError):
                            LOG.exception("Could not start Unity Capture")
                            stream_error = (
                                "Unity Video Capture недоступна. Зарегистрируйте её через "
                                "Install.bat или закройте другое приложение, которое отправляет в неё видео."
                            )

                active = settings.preview or virtual is not None
                is_webcam = settings.source == CAMERA
                if webcam is not None and (not active or not is_webcam):
                    webcam.release()
                    webcam = None
                for slot, (path, player) in list(files.items()):
                    same_file = slot < len(settings.paths) and settings.paths[slot] == path
                    if not active or not same_file:
                        if same_file:
                            bookmarks[slot] = (path, (player.position, player.seek_id))
                        player.close()
                        del files[slot]
                for slot, (path, _) in list(bookmarks.items()):
                    if slot >= len(settings.paths) or settings.paths[slot] != path:
                        del bookmarks[slot]

                activated = key != previous_key
                if activated or not active:
                    retry_at = 0.0
                    source_error = ""
                previous_key = key if active else None
                frame = None
                player = None
                if active and started >= retry_at:
                    try:
                        if is_webcam:
                            if webcam is None:
                                webcam, frame = open_webcam()
                            else:
                                ok, frame = webcam.read()
                                if not ok or frame is None:
                                    raise RuntimeError("Веб-камера перестала передавать изображение. Повторяем подключение.")
                        elif key[1]:
                            if settings.source not in files:
                                path, bookmark = bookmarks.get(settings.source, (key[1], (0, 0)))
                                files[settings.source] = (path, VideoFile(path, bookmark))
                            player = files[settings.source][1]
                            frame = player.read(time.monotonic(), settings.playback[settings.source], activated)
                        else:
                            raise RuntimeError("Выберите источник.")
                        source_error = ""
                    except (RuntimeError, OSError, cv2.error) as error:
                        source_error = str(error) if isinstance(error, RuntimeError) else "Не удалось получить кадр."
                        if webcam is not None:
                            webcam.release()
                            webcam = None
                        if settings.source in files:
                            files.pop(settings.source)[1].close()
                        retry_at = time.monotonic() + RETRY_SECONDS

                framing = settings.camera if settings.source < 0 else settings.videos[settings.source]
                if frame is not previous_frame or framing != previous_framing:
                    rendered = frame_output(frame, framing) if frame is not None else None
                    previous_frame, previous_framing = frame, framing
                if virtual is not None:
                    try:
                        virtual.send(rendered if rendered is not None else blank)
                    except (RuntimeError, ValueError, OSError):
                        LOG.exception("Could not send a frame to Unity Capture")
                        virtual.close()
                        virtual = None
                        stream_error = "Передача в Unity Video Capture прервалась. Запустите трансляцию снова."

                with self._lock:
                    self._result = Result(
                        key, rendered, source_error, last_stream, stream_error,
                        frame.shape if frame is not None else (),
                        player.position if player else 0,
                        player.total_frames if player else 0,
                        player.fps if player else 0.0,
                        player.seek_id if player else 0,
                        frame,
                    )
                self._quit.wait(max(0, (1 / FPS if active else 0.05) - (time.monotonic() - started)))
        finally:
            if webcam is not None:
                webcam.release()
            if virtual is not None:
                virtual.close()
            for _, player in files.values():
                player.close()
