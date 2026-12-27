"""View and control a LAN EDF2027 host as player 2. Requires Pillow and a controller."""

from __future__ import annotations

import argparse
import ctypes
from io import BytesIO
import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk

from lan_audio import CHANNELS, FRAME_BYTES, SAMPLE_RATE
from lan_video import recv_exact, recv_frame
from net_pad_client import PadState, XInputState, pack_packet


class LanClient(tk.Tk):
    def __init__(self, host: str, video_port: int, pad_port: int, audio_port: int,
                 token: str, slot: int) -> None:
        super().__init__()
        self.title("EDF2027 LAN Co-op Client")
        self.geometry("1100x690")
        self.host, self.video_port, self.pad_port, self.audio_port = host, video_port, pad_port, audio_port
        self.token, self.slot = token, slot
        self.frames: queue.Queue[bytes] = queue.Queue(maxsize=2)
        self.stop = threading.Event()
        self.photo = None
        self.status = tk.StringVar(value="Connecting to host...")
        self.image = ttk.Label(self, anchor="center")
        self.image.pack(fill="both", expand=True)
        ttk.Label(self, textvariable=self.status).pack(fill="x", padx=10, pady=6)
        self.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self._video_worker, daemon=True).start()
        threading.Thread(target=self._pad_worker, daemon=True).start()
        threading.Thread(target=self._audio_worker, daemon=True).start()
        self.after(30, self._show_frame)

    def _video_worker(self) -> None:
        try:
            with socket.create_connection((self.host, self.video_port), timeout=5) as connection:
                connection.sendall(self.token.encode("ascii") + b"\n")
                if recv_exact(connection, 3) != b"OK\n":
                    raise ConnectionError("video token rejected")
                connection.settimeout(45)  # allow the host game window to appear
                self.after(0, lambda: self.status.set("Connected. Player 2 input is being sent to the host."))
                first_frame = True
                while not self.stop.is_set():
                    data = recv_frame(connection)
                    if first_frame:
                        connection.settimeout(10)
                        first_frame = False
                    if self.frames.full():
                        try:
                            self.frames.get_nowait()
                        except queue.Empty:
                            pass
                    self.frames.put_nowait(data)
        except (OSError, ValueError, EOFError) as error:
            self.stop.set()
            self.after(0, lambda error=error: self.status.set(f"Video disconnected: {error}"))

    def _pad_worker(self) -> None:
        try:
            xinput = ctypes.WinDLL("xinput1_4.dll")
            xinput.XInputGetState.argtypes = [ctypes.c_ulong, ctypes.POINTER(XInputState)]
            xinput.XInputGetState.restype = ctypes.c_ulong
            token_number = int(self.token, 16)
            sequence = 0
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport:
                while not self.stop.is_set():
                    state = XInputState()
                    if xinput.XInputGetState(self.slot, ctypes.byref(state)) == 0:
                        pad = state.gamepad
                        packet = pack_packet(sequence, token_number, PadState(
                            pad.buttons, pad.left_trigger, pad.right_trigger,
                            pad.lx, pad.ly, pad.rx, pad.ry))
                        transport.sendto(packet, (self.host, self.pad_port))
                        sequence = (sequence + 1) & 0xFFFFFFFF
                    time.sleep(1 / 60)
        except (OSError, ValueError, AttributeError) as error:
            self.after(0, lambda error=error: self.status.set(f"Controller unavailable: {error}"))

    def _audio_worker(self) -> None:
        try:
            import sounddevice as sd
            with socket.create_connection((self.host, self.audio_port), timeout=5) as connection:
                connection.sendall(self.token.encode("ascii") + b"\n")
                if recv_exact(connection, 3) != b"OK\n":
                    raise ConnectionError("audio token rejected")
                connection.settimeout(10)
                with sd.RawOutputStream(samplerate=SAMPLE_RATE, channels=CHANNELS,
                                        dtype="int16", blocksize=256, latency="low") as output:
                    while not self.stop.is_set():
                        size = int.from_bytes(recv_exact(connection, 4), "little")
                        if size != FRAME_BYTES:
                            raise ValueError("invalid audio frame size")
                        output.write(recv_exact(connection, size))
        except Exception as error:
            if not self.stop.is_set():
                self.after(0, lambda error=error: self.status.set(f"Audio unavailable: {error}"))

    def _show_frame(self) -> None:
        try:
            data = self.frames.get_nowait()
        except queue.Empty:
            pass
        else:
            from PIL import Image, ImageTk
            frame = Image.open(BytesIO(data))
            self.photo = ImageTk.PhotoImage(frame)
            self.image.configure(image=self.photo)
        if not self.stop.is_set():
            self.after(30, self._show_frame)

    def close(self) -> None:
        self.stop.set()
        self.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="LAN IP of the PC running EDF2027")
    parser.add_argument("--video-port", type=int, default=34818)
    parser.add_argument("--pad-port", type=int, default=34817)
    parser.add_argument("--audio-port", type=int, default=34820)
    parser.add_argument("--token", required=True)
    parser.add_argument("--slot", type=int, default=0, choices=range(4), metavar="0-3")
    args = parser.parse_args(argv)
    try:
        if len(args.token) != 16 or int(args.token, 16) == 0:
            raise ValueError
    except ValueError:
        parser.error("token must be 16 nonzero hex digits")
    if not all(1 <= port <= 65535 for port in (args.video_port, args.pad_port, args.audio_port)):
        parser.error("ports must be 1..65535")
    LanClient(args.host, args.video_port, args.pad_port, args.audio_port, args.token, args.slot).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
