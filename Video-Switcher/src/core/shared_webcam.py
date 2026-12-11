"""Read the Windows camera frame server without taking exclusive control."""

import asyncio
import threading
import time

import cv2
import numpy as np
from winrt.runtime import ApartmentType, init_apartment, uninit_apartment
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.capture import (
    MediaCapture, MediaCaptureInitializationSettings, MediaCaptureMemoryPreference,
    MediaCaptureSharingMode, StreamingCaptureMode,
)
from winrt.windows.media.capture.frames import MediaFrameReaderStartStatus, MediaFrameSourceGroup, MediaFrameSourceKind
from winrt.windows.storage.streams import Buffer


def camera_key(path):
    return (path or "").casefold().removeprefix("@device:pnp:").partition("#{")[0]


class SharedWebcam:
    def __init__(self):
        self.runner = asyncio.Runner()
        self.capture = self.reader = self.token = None
        self.ready = threading.Event()
        self.apartment = False
        self.buffer = None

    def open(self, key, name):
        init_apartment(ApartmentType.MULTI_THREADED)
        self.apartment = True
        self.runner.run(asyncio.wait_for(self.start(key, name), timeout=4))

    async def start(self, key, name):
        groups = await MediaFrameSourceGroup.find_all_async()
        group = next((item for item in groups if camera_key(item.id) == key), None)
        if group is None:
            candidates = [item for item in groups if item.display_name.casefold() == name.casefold()]
            if len(candidates) != 1:
                raise RuntimeError("Устройство отсутствует в списке общих камер Windows.")
            group = candidates[0]
        settings = MediaCaptureInitializationSettings()
        settings.source_group = group
        settings.sharing_mode = MediaCaptureSharingMode.SHARED_READ_ONLY
        settings.streaming_capture_mode = StreamingCaptureMode.VIDEO
        settings.memory_preference = MediaCaptureMemoryPreference.CPU
        self.capture = MediaCapture()
        await self.capture.initialize_with_settings_async(settings)
        source = next((item for item in self.capture.frame_sources.values()
                       if item.info.source_kind == MediaFrameSourceKind.COLOR), None)
        if source is None:
            raise RuntimeError("Камера Windows не предоставила цветовой поток.")
        self.reader = await self.capture.create_frame_reader_async(source)
        self.token = self.reader.add_frame_arrived(lambda *_: self.ready.set())
        if await self.reader.start_async() != MediaFrameReaderStartStatus.SUCCESS:
            raise RuntimeError("Windows не запустила общий поток камеры.")

    def read(self):
        deadline = time.monotonic() + 0.45
        while self.ready.wait(max(0, deadline - time.monotonic())):
            self.ready.clear()
            reference = self.reader.try_acquire_latest_frame()
            if reference is not None:
                with reference:
                    video = reference.video_media_frame
                    bitmap = video.software_bitmap if video is not None else None
                    if bitmap is not None:
                        with bitmap:
                            if bitmap.bitmap_pixel_format == BitmapPixelFormat.BGRA8:
                                return True, self.copy_frame(bitmap)
                            with SoftwareBitmap.convert(bitmap, BitmapPixelFormat.BGRA8) as converted:
                                return True, self.copy_frame(converted)
            if time.monotonic() >= deadline:
                break
        return False, None

    def copy_frame(self, bitmap):
        width, height = bitmap.pixel_width, bitmap.pixel_height
        size = width * height * 4
        if self.buffer is None or self.buffer.capacity != size:
            self.buffer = Buffer(size)
            self.buffer.length = size
        bitmap.copy_to_buffer(self.buffer)
        bgra = np.frombuffer(memoryview(self.buffer), dtype=np.uint8).reshape((height, width, 4))
        return cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)

    def release(self):
        try:
            if self.reader is not None:
                try:
                    if self.token is not None:
                        self.reader.remove_frame_arrived(self.token)
                finally:
                    self.reader.close()
        finally:
            try:
                if self.capture is not None:
                    self.capture.close()
            finally:
                self.reader = self.capture = self.buffer = None
                self.runner.close()
                if self.apartment:
                    uninit_apartment()
