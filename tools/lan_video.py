"""LAN game-window capture and length-framed JPEG transport for EDF2027."""

from __future__ import annotations

from io import BytesIO
import hmac
import socket
import struct
import threading
import time

MAX_FRAME_BYTES = 2 * 1024 * 1024


def capture_edf_window():
    """Capture only the EDF2027 window, including when it is occluded."""
    try:
        import win32gui
        import win32ui
        from PIL import Image
    except ImportError as error:
        raise RuntimeError("LAN video host needs Pillow and pywin32") from error
    import ctypes
    handle = win32gui.FindWindow(None, "EDF2027")
    if not handle:
        raise RuntimeError("EDF2027 window not found; start the game first")
    left, top, right, bottom = win32gui.GetWindowRect(handle)
    width, height = right - left, bottom - top
    if width < 64 or height < 64:
        raise RuntimeError("EDF2027 window has invalid dimensions")
    window_dc = source_dc = memory_dc = bitmap = None
    try:
        window_dc = win32gui.GetWindowDC(handle)
        source_dc = win32ui.CreateDCFromHandle(window_dc)
        memory_dc = source_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(source_dc, width, height)
        memory_dc.SelectObject(bitmap)
        print_window = ctypes.windll.user32.PrintWindow
        print_window.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint)
        print_window.restype = ctypes.c_bool
        if not print_window(handle, memory_dc.GetSafeHdc(), 2):
            raise RuntimeError("EDF2027 window capture failed")
        pixels = bitmap.GetBitmapBits(True)
        return Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1).copy()
    except Exception as error:
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError("EDF2027 window capture failed") from error
    finally:
        # The game window can vanish while PrintWindow runs. Release every GDI
        # resource independently so one failed release does not hide the frame error.
        for release in (
            lambda: win32gui.DeleteObject(bitmap.GetHandle()) if bitmap else None,
            lambda: memory_dc.DeleteDC() if memory_dc else None,
            lambda: source_dc.DeleteDC() if source_dc else None,
            lambda: win32gui.ReleaseDC(handle, window_dc) if window_dc else None,
        ):
            try:
                release()
            except Exception:
                pass


def encode_frame(image, max_width: int = 1280, quality: int = 60) -> bytes:
    from PIL import Image
    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.BILINEAR)
    stream = BytesIO()
    image.convert("RGB").save(stream, format="JPEG", quality=quality, optimize=False)
    data = stream.getvalue()
    if len(data) > MAX_FRAME_BYTES:
        raise ValueError("video frame too large")
    return data


def recv_exact(connection: socket.socket, count: int) -> bytes:
    result = bytearray()
    while len(result) < count:
        part = connection.recv(count - len(result))
        if not part:
            raise EOFError("video connection closed")
        result.extend(part)
    return bytes(result)


def recv_frame(connection: socket.socket) -> bytes:
    size = struct.unpack("<I", recv_exact(connection, 4))[0]
    if not 0 < size <= MAX_FRAME_BYTES:
        raise ValueError("invalid video frame size")
    return recv_exact(connection, size)


def send_frame(connection: socket.socket, frame: bytes) -> None:
    if not 0 < len(frame) <= MAX_FRAME_BYTES:
        raise ValueError("invalid video frame size")
    connection.sendall(struct.pack("<I", len(frame)) + frame)


def serve_client(connection: socket.socket, token: str, fps: int = 15,
                 capture=None, stop_event: threading.Event | None = None) -> bool:
    """Authenticate one client, then stream until it disconnects or the game closes."""
    if capture is None:
        capture = capture_edf_window
    connection.settimeout(5)
    try:
        presented = bytearray()
        while len(presented) < 32 and not presented.endswith(b"\n"):
            presented.extend(recv_exact(connection, 1))
        if not hmac.compare_digest(bytes(presented).strip(), token.encode("ascii")):
            return False
        connection.sendall(b"OK\n")
        connection.settimeout(10)
        first_frame_deadline = time.monotonic() + 30
        sent_frame = False
        while stop_event is None or not stop_event.is_set():
            started = time.monotonic()
            try:
                frame = encode_frame(capture())
            except RuntimeError:
                if sent_frame or time.monotonic() >= first_frame_deadline:
                    raise
                time.sleep(0.25)
                continue
            send_frame(connection, frame)
            sent_frame = True
            time.sleep(max(0, 1 / fps - (time.monotonic() - started)))
        return True
    except (OSError, EOFError, RuntimeError):
        return True


def open_video_listener(bind: str, port: int) -> socket.socket:
    if not 1 <= port <= 65535:
        raise ValueError("invalid video port")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((bind, port))
        listener.listen(1)
        listener.settimeout(0.5)
        return listener
    except BaseException:
        listener.close()
        raise


def serve_video(bind: str, port: int, token: str, fps: int = 15,
                stop_event: threading.Event | None = None,
                listener: socket.socket | None = None, capture=None) -> None:
    if not 1 <= port <= 65535 or not 1 <= fps <= 60:
        raise ValueError("invalid port or frame rate")
    if listener is None:
        listener = open_video_listener(bind, port)
    with listener:
        print(f"EDF2027 video: listening on {bind}:{port}")
        while stop_event is None or not stop_event.is_set():
            try:
                connection, address = listener.accept()
            except socket.timeout:
                continue
            with connection:
                authenticated = serve_client(connection, token, fps, capture, stop_event)
                print(f"Video client disconnected: {address[0]}" if authenticated else
                      f"Rejected video client {address[0]}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=34818)
    parser.add_argument("--token", required=True, help="same 16 hex digits as the LAN pad session")
    parser.add_argument("--fps", type=int, default=15)
    args = parser.parse_args()
    if len(args.token) != 16 or any(c not in "0123456789abcdefABCDEF" for c in args.token) or int(args.token, 16) == 0:
        parser.error("token must be 16 nonzero hex digits")
    serve_video(args.bind, args.port, args.token, args.fps)
