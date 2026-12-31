"""Reconnectable authenticated LAN guest streams, separate from Tk widgets."""

from __future__ import annotations

import socket
import threading
from typing import Callable

from lan_audio import FRAME_BYTES
from lan_video import recv_exact, recv_frame


def receive_video(host: str, port: int, token: str, stop: threading.Event,
                  on_frame: Callable[[bytes], None],
                  on_status: Callable[[bool, str], None], retry_seconds: float = 2) -> None:
    while not stop.is_set():
        on_status(False, "Connecting to host...")
        try:
            with socket.create_connection((host, port), timeout=5) as connection:
                connection.sendall(token.encode("ascii") + b"\n")
                if recv_exact(connection, 3) != b"OK\n":
                    raise ConnectionError("video token rejected")
                connection.settimeout(45)  # host may still be opening the game window
                on_status(False, "Authenticated; waiting for game window...")
                first_frame = True
                while not stop.is_set():
                    frame = recv_frame(connection)
                    if first_frame:
                        connection.settimeout(10)
                        on_status(True, "Streaming")
                        first_frame = False
                    on_frame(frame)
        except (OSError, ValueError, EOFError) as error:
            if not stop.is_set():
                on_status(False, f"Disconnected: {error}; reconnecting...")
                stop.wait(retry_seconds)
    on_status(False, "Stopped")


def receive_audio(host: str, port: int, token: str, stop: threading.Event,
                  on_frame: Callable[[bytes], None],
                  on_status: Callable[[str], None], retry_seconds: float = 2) -> None:
    while not stop.is_set():
        on_status("Connecting to host...")
        try:
            with socket.create_connection((host, port), timeout=5) as connection:
                connection.sendall(token.encode("ascii") + b"\n")
                if recv_exact(connection, 3) != b"OK\n":
                    raise ConnectionError("audio token rejected")
                connection.settimeout(45)
                on_status("Authenticated; waiting for game audio...")
                first_frame = True
                while not stop.is_set():
                    size = int.from_bytes(recv_exact(connection, 4), "little")
                    if size != FRAME_BYTES:
                        raise ValueError("invalid audio frame size")
                    on_frame(recv_exact(connection, size))
                    if first_frame:
                        on_status("Streaming")
                        first_frame = False
        except (OSError, ValueError, EOFError) as error:
            if not stop.is_set():
                on_status(f"Disconnected: {error}; reconnecting...")
                stop.wait(retry_seconds)
    on_status("Stopped")
