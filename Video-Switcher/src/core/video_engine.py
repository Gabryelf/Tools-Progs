import logging
import math
import queue
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np
from cv2_enumerate_cameras import enumerate_cameras

from src.core.framing import DEFAULT_OUTPUT_SIZE, Framing, frame_output
from src.core.physical_camera import CAMERA_HARDWARE_ID, PhysicalCamera
from src.core.shared_webcam import SharedWebcam, camera_key

FPS = 30
NO_SOURCE, CAMERA, VIDEO_SLOTS = -2, -1, 3
RETRY_SECONDS = 1.0
CAMERA_SCAN_SECONDS = 3.0
BLACK_FRAME_TIMEOUT = 0.9
CAMERA_ERRORS = (RuntimeError, OSError, ImportError, AttributeError, TypeError, ValueError, cv2.error)
LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Playback:
    restart: bool = True
    paused: bool = False
    seek_id: int = 0
    seek_frame: int = 0
    scrubbing: bool = False


@dataclass(frozen=True)
class Settings:
    source: int = CAMERA
    paths: tuple[str, ...] = ("",) * VIDEO_SLOTS
    camera: Framing = Framing(mirror=True)
    videos: tuple[Framing, ...] = (Framing(),) * VIDEO_SLOTS
    preview: bool = False
    stream: int = 0
    playback: tuple[Playback, ...] = (Playback(),) * VIDEO_SLOTS
    camera_id: str = ""
    output_size: tuple[int, int] = DEFAULT_OUTPUT_SIZE

    @property
    def source_key(self):
        if self.source == CAMERA:
            return CAMERA, self.camera_id
        return self.source, "" if self.source < 0 else self.paths[self.source]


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
    camera_name: str = ""
    output_size: tuple[int, int] = DEFAULT_OUTPUT_SIZE
    stream_ready: bool = False


def discover_webcams():
    devices = {}
    for backend in (cv2.CAP_MSMF, cv2.CAP_DSHOW):
        try:
            candidates = list(enumerate_cameras(backend))
        except (RuntimeError, OSError, cv2.error):
            LOG.debug("Could not list cameras via %s", backend, exc_info=True)
            continue
        for device in candidates:
            name, path = device.name.casefold(), (device.path or "").casefold()
            if "virtual camera" in name or "unity video capture" in name or path.startswith("@device:sw:"):
                continue
            # The two Windows APIs append different interface GUIDs to the same hardware path.
            key = camera_key(path)
            key = key or f"{backend}:{device.index}:{name}"
            devices.setdefault(key, []).append(device)
    return devices


def close_webcam(capture):
    try:
        capture.release()
    except CAMERA_ERRORS:
        LOG.debug("Could not close the camera cleanly", exc_info=True)


def first_camera_frame(capture):
    deadline = time.monotonic() + BLACK_FRAME_TIMEOUT
    while time.monotonic() < deadline:
        ok, frame = capture.read()
        if not ok or frame is None:
            break
        if frame.any():
            return frame
    return None


def open_webcam(devices, camera_id):
    candidates = sorted(devices, key=lambda key: key != camera_id)
    for key in candidates:
        alternatives = devices[key]
        name = alternatives[0].name
        shared = SharedWebcam()
        keep = False
        try:
            shared.open(key, name)
            frame = first_camera_frame(shared)
            if frame is not None:
                keep = True
                return shared, frame, key, name
        except CAMERA_ERRORS:
            LOG.debug("Could not read webcam %s in Windows shared mode", name, exc_info=True)
        finally:
            if not keep:
                close_webcam(shared)

        # A legacy DirectShow grab can take exclusive ownership of an MF-capable device.
        # Keep retries on the Windows frame-server paths for cameras shared with browsers.
        mf_devices = [device for device in alternatives if device.backend == cv2.CAP_MSMF]
        for device in mf_devices or alternatives:
            capture = cv2.VideoCapture()
            keep = False
            try:
                if capture.open(device.index, device.backend):
                    frame = first_camera_frame(capture)
                    if frame is not None:
                        keep = True
                        return capture, frame, key, device.name
            except CAMERA_ERRORS:
                LOG.debug("Could not read webcam %s via %s", device.name, device.backend, exc_info=True)
            finally:
                if not keep:
                    close_webcam(capture)
    if devices:
        raise RuntimeError("Веб-камера не отдаёт кадры. Пробуем подключить снова…")
    raise RuntimeError("Веб-камера не найдена. Проверьте подключение и доступ в Windows.")


@dataclass(frozen=True)
class CameraState:
    devices: tuple[tuple[str, str], ...] = ()
    requested_id: str = ""
    active_id: str = ""
    name: str = ""
    frame: np.ndarray | None = None
    error: str = ""


class CameraFeed:
    def __init__(self, camera_id):
        self._lock = threading.Lock()
        self._requested = camera_id
        self._enabled = True
        self._state = CameraState(requested_id=camera_id)
        self._quit = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def select(self, camera_id, enabled):
        with self._lock:
            self._requested = camera_id
            self._enabled = enabled

    def snapshot(self):
        with self._lock:
            return self._state

    def close(self):
        self._quit.set()

    def _run(self):
        capture = None
        devices = {}
        camera_list = ()
        requested = active_id = name = ""
        scan_at = retry_at = 0.0
        black_since = None
        last_frame = None
        error = ""
        try:
            while not self._quit.is_set():
                started = time.monotonic()
                with self._lock:
                    selected, enabled = self._requested, self._enabled
                if started >= scan_at:
                    refreshed = discover_webcams()
                    if selected and selected in refreshed and selected not in devices and active_id != selected:
                        if capture is not None:
                            close_webcam(capture)
                            capture = None
                        retry_at = 0.0
                    devices = refreshed
                    camera_list = tuple((key, items[0].name) for key, items in devices.items())
                    scan_at = time.monotonic() + (CAMERA_SCAN_SECONDS if devices else RETRY_SECONDS)
                if selected != requested:
                    requested = selected
                    retry_at = 0.0
                    if capture is not None and requested != active_id:
                        close_webcam(capture)
                        capture = None
                if not enabled:
                    if capture is not None:
                        close_webcam(capture)
                        capture = None
                    active_id, name, last_frame = "", "", None
                    retry_at = 0
                    with self._lock:
                        self._state = CameraState(camera_list, selected)
                    self._quit.wait(0.05)
                    continue
                frame = None
                if started >= retry_at:
                    try:
                        if capture is None:
                            capture, frame, active_id, name = open_webcam(devices, requested)
                            black_since = None
                        else:
                            ok, frame = capture.read()
                            if not ok or frame is None:
                                raise RuntimeError("Веб-камера перестала передавать изображение. Повторяем подключение.")
                        if frame.any():
                            last_frame = frame
                            black_since = None
                        else:
                            black_since = time.monotonic() if black_since is None else black_since
                            if time.monotonic() - black_since >= BLACK_FRAME_TIMEOUT:
                                raise RuntimeError("Веб-камера передаёт пустые кадры. Повторяем подключение…")
                            frame = last_frame
                        error = ""
                    except CAMERA_ERRORS as exc:
                        error = str(exc) if isinstance(exc, RuntimeError) else "Не удалось получить кадр с веб-камеры."
                        if capture is not None:
                            close_webcam(capture)
                            capture = None
                        active_id = name = ""
                        frame = None
                        retry_at = time.monotonic() + RETRY_SECONDS
                        scan_at = min(scan_at, retry_at)
                with self._lock:
                    self._state = CameraState(camera_list, requested, active_id, name, frame, error)
                self._quit.wait(max(0, 1 / FPS - (time.monotonic() - started)))
        finally:
            if capture is not None:
                close_webcam(capture)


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
        self.frame = self.first_frame = None
        self.rewind = False
        self.deadline = 0.0
        try:
            self.first_frame = self.seek(0, time.monotonic())
            position, self.seek_id = bookmark
            if position:
                self.seek(position, time.monotonic())
        except (RuntimeError, OSError, cv2.error):
            self.close()
            raise

    def seek(self, frame_index, now):
        if self.total_frames:
            frame_index = min(frame_index, self.total_frames - 1)
        if frame_index != self.position or self.frame is None:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
            self.rewind = False
            self.decode()
        self.deadline = now + self.period
        return self.frame

    def read(self, now, playback, activated):
        if playback.seek_id != self.seek_id:
            frame = self.seek(playback.seek_frame, now)
            self.seek_id = playback.seek_id
            return frame
        if activated:
            if playback.restart:
                self.rewind = self.rewind or self.position != 0
                self.frame, self.position = self.first_frame, 0
            self.deadline = now + self.period
            return self.frame
        if playback.paused or playback.scrubbing:
            self.deadline = now + self.period
            return self.frame
        if now < self.deadline:
            return self.frame
        if self.rewind:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, 1)
            self.rewind = False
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


class VideoLoader:
    """Prepare a decoder and its first frame without blocking the current source."""

    def __init__(self):
        self.jobs = queue.SimpleQueue()
        self.results = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._closed = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self):
        with self._lock:
            self._closed = True
            self.jobs.put(None)
            while not self.results.empty():
                _, _, player, _ = self.results.get()
                if player is not None:
                    player.close()

    def _run(self):
        while (job := self.jobs.get()) is not None:
            slot, path, bookmark = job
            try:
                player, error = VideoFile(path, bookmark), ""
            except (RuntimeError, OSError, cv2.error) as exc:
                player, error = None, str(exc) if isinstance(exc, RuntimeError) else "Не удалось открыть MP4."
            with self._lock:
                if self._closed:
                    if player is not None:
                        player.close()
                    return
                self.results.put((slot, path, player, error))


class VideoEngine:
    """Compose the selected source and publish it through the physical camera filter."""

    def __init__(self, camera_id=""):
        self._lock = threading.Lock()
        self._settings = Settings()
        self._result = Result()
        self._quit = threading.Event()
        self.webcam = CameraFeed(camera_id)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def configure(self, settings):
        with self._lock:
            self._settings = settings
        self.webcam.select(settings.camera_id, not settings.stream or settings.source == CAMERA)

    def result(self):
        with self._lock:
            return self._result

    def shutdown(self):
        self._quit.set()
        self.webcam.close()

    def _run(self):
        publisher = None
        loader = VideoLoader()
        files, bookmarks, failures = {}, {}, {}
        loading = False
        previous_key = None
        last_stream, output_size = 0, DEFAULT_OUTPUT_SIZE
        stream_error = source_error = ""
        blank = np.zeros((output_size[1], output_size[0], 3), dtype=np.uint8)
        previous_frame = previous_framing = rendered = None

        try:
            while not self._quit.is_set():
                started = time.monotonic()
                with self._lock:
                    settings = self._settings
                key = settings.source_key
                size_changed = settings.output_size != output_size
                if size_changed:
                    output_size = settings.output_size
                    blank = np.zeros((output_size[1], output_size[0], 3), dtype=np.uint8)
                if last_stream != settings.stream or (last_stream and size_changed):
                    if publisher is not None:
                        publisher.close()
                        publisher = None
                    last_stream = settings.stream
                    stream_error = ""
                    if last_stream:
                        try:
                            publisher = PhysicalCamera()
                        except OSError as exc:
                            LOG.exception("Could not open the physical camera filter")
                            if exc.winerror == 5:
                                stream_error = "Запустите Video Switcher от имени администратора."
                            else:
                                stream_error = "Фильтр Integrated Camera недоступен. Проверьте установку драйвера."


                active = settings.preview or publisher is not None
                for slot, (path, player) in list(files.items()):
                    if slot >= len(settings.paths) or settings.paths[slot] != path:
                        player.close()
                        del files[slot]
                if not loader.results.empty():
                    slot, path, player, error = loader.results.get()
                    loading = False
                    if slot < len(settings.paths) and settings.paths[slot] == path:
                        if player is None:
                            failures[(slot, path)] = (error, started + RETRY_SECONDS)
                        else:
                            failures.pop((slot, path), None)
                            bookmarks.pop((slot, path), None)
                            files[slot] = (path, player)
                    elif player is not None:
                        player.close()

                paths = {(slot, path) for slot, path in enumerate(settings.paths) if path}
                for stale in (failures.keys() | bookmarks.keys()) - paths:
                    failures.pop(stale, None)
                    bookmarks.pop(stale, None)
                if not loading:
                    pending = sorted(paths, key=lambda entry: (entry[0] != settings.source, entry[0]))
                    for slot, path in pending:
                        if slot not in files and started >= failures.get((slot, path), ("", 0.0))[1]:
                            loader.jobs.put((slot, path, bookmarks.get((slot, path), (0, 0))))
                            loading = True
                            break

                camera = self.webcam.snapshot()
                frame = player = None
                source_error = ""
                physical_source = bool(
                    publisher is not None and settings.source == CAMERA and (
                        CAMERA_HARDWARE_ID in (camera.active_id or settings.camera_id).casefold()
                        or camera.name.casefold() == "integrated camera"
                    )
                )
                if publisher is not None:
                    try:
                        publisher.set_source_mode(physical_source)
                    except OSError:
                        LOG.exception("Could not configure the physical camera source")
                        publisher.close()
                        publisher = None
                        stream_error = "Не удалось настроить источник Integrated Camera."
                if physical_source and publisher is not None:
                    try:
                        frame = publisher.read_source()
                    except (OSError, ValueError, cv2.error):
                        LOG.exception("Could not read the physical source frame")
                    if frame is None:
                        source_error = "Ожидание исходного кадра Integrated Camera…"
                elif active and settings.source == CAMERA and camera.requested_id == settings.camera_id:
                    frame, source_error = camera.frame, camera.error
                elif active and settings.source >= 0:
                    if not key[1]:
                        source_error = "Выберите источник."
                    elif settings.source in files:
                        _, player = files[settings.source]
                        try:
                            frame = player.read(started, settings.playback[settings.source], key != previous_key)
                        except (RuntimeError, OSError, cv2.error) as exc:
                            source_error = str(exc) if isinstance(exc, RuntimeError) else "Не удалось прочитать кадр MP4."
                            bookmarks[key] = (player.position, player.seek_id)
                            failures[key] = (source_error, started + RETRY_SECONDS)
                            del files[settings.source]
                            player.close()
                            player = None
                    else:
                        source_error = failures.get(key, ("", 0.0))[0]
                previous_key = key if frame is not None else None

                framing = settings.camera if settings.source < 0 else settings.videos[settings.source]
                if frame is not previous_frame or framing != previous_framing or size_changed:
                    rendered = frame_output(frame, framing, output_size) if frame is not None else None
                    previous_frame, previous_framing = frame, framing
                stream_ready = False
                if publisher is not None:
                    try:
                        stream_ready = publisher.send(rendered if rendered is not None else blank)
                    except (OSError, ValueError, cv2.error):
                        LOG.exception("Could not publish a frame to the physical camera filter")
                        publisher.close()
                        publisher = None
                        stream_error = "Передача в Integrated Camera прервалась. Запустите трансляцию снова."


                with self._lock:
                    self._result = Result(
                        key, rendered, source_error, last_stream, stream_error,
                        frame.shape if frame is not None else (),
                        player.position if player else 0,
                        player.total_frames if player else 0,
                        player.fps if player else 0.0,
                        player.seek_id if player else 0,
                        frame,
                        camera.name if settings.source == CAMERA and frame is not None else "",
                        output_size,
                        stream_ready,
                    )
                self._quit.wait(max(0, (1 / FPS if active else 0.05) - (time.monotonic() - started)))
        finally:
            loader.close()
            if publisher is not None:
                publisher.close()
            for _, player in files.values():
                player.close()
