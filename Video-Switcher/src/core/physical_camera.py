import ctypes
import struct
import time
from ctypes import wintypes

import cv2
import numpy as np

from src.core.framing import Framing, frame_output


_STATUS = struct.Struct("<IIIIII")
_FRAME_HEADER = struct.Struct("<III")
_GET_FORMAT = 0x22A000
_PUBLISH = 0x22A004
_SOURCE_MODE = 0x22A008
_GET_SOURCE = 0x22A00C
_MJPG = int.from_bytes(b"MJPG", "little")
_YUY2 = int.from_bytes(b"YUY2", "little")
CAMERA_HARDWARE_ID = "vid_0c45&pid_64ab&mi_00"
_INVALID_HANDLE = ctypes.c_void_p(-1).value

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateFileW.argtypes = (
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
)
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.DeviceIoControl.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
)
_kernel32.DeviceIoControl.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CloseHandle.restype = wintypes.BOOL


class PhysicalCamera:
    def __init__(self):
        handle = _kernel32.CreateFileW(
            r"\\.\Global\VideoSwitcherCameraFrames", 0x40000000, 0, None, 3, 0, None,
        )
        if handle == _INVALID_HANDLE:
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = handle
        self.source_mode = False
        self.source_sequence = None
        self.source_frame = None
        self.last_replacement_at = float("-inf")
        try:
            self.last_replaced = self.status()[3]
        except OSError:
            self.close()
            raise

    def _control(self, code, payload=b"", response_size=0):
        response = ctypes.create_string_buffer(response_size) if response_size else None
        written = wintypes.DWORD()
        if not _kernel32.DeviceIoControl(
            self.handle, code, payload or None, len(payload),
            response, response_size, ctypes.byref(written), None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if response is not None:
            return response.raw[:written.value]

    def status(self):
        return _STATUS.unpack(self._control(_GET_FORMAT, response_size=_STATUS.size))

    def publish(self, frame, width, height, fourcc):
        if frame.shape[:2] != (height, width):
            frame = frame_output(frame, Framing(fill=False), (width, height))
        if fourcc == _MJPG:
            ok, pixels = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 83])
            if not ok:
                raise ValueError("Could not encode the frame as JPEG.")
        else:
            pixels = cv2.cvtColor(frame, cv2.COLOR_BGR2YUV_YUY2)
        self._control(_PUBLISH, _FRAME_HEADER.pack(width, height, fourcc) + pixels.tobytes())

    def send(self, frame):
        width, height, fourcc, replaced, _, _ = self.status()
        now = time.monotonic()
        if replaced != self.last_replaced:
            self.last_replaced = replaced
            self.last_replacement_at = now
        if width and height:
            self.publish(frame, width, height, fourcc)
        return now - self.last_replacement_at < 1.0

    def set_source_mode(self, enabled):
        if enabled != self.source_mode:
            self._control(_SOURCE_MODE, bytes([enabled]))
            self.source_mode = enabled
            self.source_sequence = None
            self.source_frame = None

    def read_source(self):
        _, _, _, _, size, sequence = self.status()
        if not size:
            return None
        if sequence == self.source_sequence:
            return self.source_frame
        try:
            data = self._control(_GET_SOURCE, response_size=size)
        except OSError as exc:
            if exc.winerror in (122, 232):
                # The next frame can have a different JPEG length.
                return self.source_frame
            raise
        width, height, fourcc = _FRAME_HEADER.unpack_from(data)
        pixels = np.frombuffer(data, dtype=np.uint8, offset=_FRAME_HEADER.size)
        if fourcc == _MJPG:
            self.source_frame = cv2.imdecode(pixels, cv2.IMREAD_COLOR)
        elif fourcc == _YUY2:
            self.source_frame = cv2.cvtColor(pixels.reshape(height, width, 2), cv2.COLOR_YUV2BGR_YUY2)
        self.source_sequence = sequence
        return self.source_frame

    def close(self):
        if self.handle is not None:
            _kernel32.CloseHandle(self.handle)
            self.handle = None
