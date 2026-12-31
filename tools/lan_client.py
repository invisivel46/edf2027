"""View and control a LAN EDF2027 host as player 2. Requires Pillow and a controller."""

from __future__ import annotations

import argparse
import ctypes
from io import BytesIO
import queue
import re
import socket
import threading
import tkinter as tk
from tkinter import ttk

from lan_audio import CHANNELS, SAMPLE_RATE
from lan_client_transport import receive_audio, receive_video
from net_pad_client import PadState, XInputState, pack_packet


class LanClient(tk.Tk):
    def __init__(self, host: str, video_port: int, pad_port: int, audio_port: int,
                 token: str, slot: int) -> None:
        super().__init__()
        self.title("EDF2027 Co-op  |  Player 2")
        self.geometry("1100x690")
        self.host, self.video_port, self.pad_port, self.audio_port = host, video_port, pad_port, audio_port
        self.token, self.slot = token, slot
        self.frames: queue.Queue[bytes] = queue.Queue(maxsize=2)
        self.events: queue.Queue[tuple[str, str, bool | None]] = queue.Queue()
        self.stop = threading.Event()
        self.video_ready = threading.Event()
        self.photo = None
        self.video_status = tk.StringVar(value="Video: connecting...")
        self.audio_status = tk.StringVar(value="Audio: connecting...")
        self.pad_status = tk.StringVar(value="Controller: waiting for video...")
        self.player_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text="Show only player 2 during split-screen play (F4)",
                        variable=self.player_only).pack(anchor="w", padx=10, pady=4)
        self.bind("<F4>", lambda _: self.player_only.set(not self.player_only.get()))
        self.bind("<F11>", lambda _: self.attributes("-fullscreen", not self.attributes("-fullscreen")))
        self.bind("<Escape>", lambda _: self.attributes("-fullscreen", False))
        self.image = ttk.Label(self, anchor="center")
        self.image.pack(fill="both", expand=True)
        for variable in (self.video_status, self.audio_status, self.pad_status):
            ttk.Label(self, textvariable=variable).pack(fill="x", padx=10, pady=2)
        self.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self._video_worker, daemon=True).start()
        threading.Thread(target=self._pad_worker, daemon=True).start()
        threading.Thread(target=self._audio_worker, daemon=True).start()
        self.after(30, self._show_frame)
        self.after(50, self._poll_events)

    def _report(self, channel: str, message: str, ready: bool | None = None) -> None:
        if channel == "video" and ready is not None:
            self.video_ready.set() if ready else self.video_ready.clear()
        self.events.put((channel, message, ready))

    def _poll_events(self) -> None:
        variables = {"video": self.video_status, "audio": self.audio_status,
                     "controller": self.pad_status}
        while True:
            try:
                channel, message, _ = self.events.get_nowait()
            except queue.Empty:
                break
            variables[channel].set(f"{channel.title()}: {message}")
        if not self.stop.is_set():
            self.after(50, self._poll_events)

    def _queue_frame(self, data: bytes) -> None:
        if self.frames.full():
            try:
                self.frames.get_nowait()
            except queue.Empty:
                pass
        self.frames.put_nowait(data)

    def _video_worker(self) -> None:
        receive_video(self.host, self.video_port, self.token, self.stop,
                      self._queue_frame, lambda ready, message: self._report("video", message, ready))

    def _pad_worker(self) -> None:
        try:
            xinput = ctypes.WinDLL("xinput1_4.dll")
            xinput.XInputGetState.argtypes = [ctypes.c_ulong, ctypes.POINTER(XInputState)]
            xinput.XInputGetState.restype = ctypes.c_ulong
            token_number = int(self.token, 16)
            sequence = 0
            last_status = None
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport:
                while not self.stop.is_set():
                    if not self.video_ready.is_set():
                        status = "Waiting for host video before sending input"
                        if status != last_status:
                            self._report("controller", status)
                            last_status = status
                        self.stop.wait(.05)
                        continue
                    state = XInputState()
                    if xinput.XInputGetState(self.slot, ctypes.byref(state)) == 0:
                        status = f"Sending player 2 input from slot {self.slot}"
                        if status != last_status:
                            self._report("controller", status)
                            last_status = status
                        pad = state.gamepad
                        packet = pack_packet(sequence, token_number, PadState(
                            pad.buttons, pad.left_trigger, pad.right_trigger,
                            pad.lx, pad.ly, pad.rx, pad.ry))
                        transport.sendto(packet, (self.host, self.pad_port))
                        sequence = (sequence + 1) & 0xFFFFFFFF
                    else:
                        status = f"Connect an XInput controller in slot {self.slot}"
                        if status != last_status:
                            self._report("controller", status)
                            last_status = status
                    self.stop.wait(1 / 60)
        except (OSError, ValueError, AttributeError) as error:
            self._report("controller", f"Unavailable: {error}")

    def _audio_worker(self) -> None:
        try:
            import sounddevice as sd
        except ImportError as error:
            self._report("audio", f"Unavailable: {error}")
            return
        while not self.stop.is_set():
            try:
                with sd.RawOutputStream(samplerate=SAMPLE_RATE, channels=CHANNELS,
                                        dtype="int16", blocksize=256, latency="low") as output:
                    receive_audio(self.host, self.audio_port, self.token, self.stop,
                                  output.write, lambda message: self._report("audio", message))
            except Exception as error:
                if not self.stop.is_set():
                    self._report("audio", f"Output unavailable: {error}; retrying...")
                    self.stop.wait(5)

    def _show_frame(self) -> None:
        try:
            data = self.frames.get_nowait()
        except queue.Empty:
            pass
        else:
            from PIL import Image, ImageTk
            try:
                frame = Image.open(BytesIO(data))
                if self.player_only.get():
                    frame = frame.crop((frame.width // 2, 0, frame.width, frame.height))
                ratio = min(self.image.winfo_width() / frame.width, self.image.winfo_height() / frame.height)
                size = (max(1, int(frame.width * ratio)), max(1, int(frame.height * ratio)))
                self.photo = ImageTk.PhotoImage(frame.resize(size, Image.Resampling.BILINEAR))
                self.image.configure(image=self.photo)
            except (OSError, ValueError) as error:
                self._report("video", f"Cannot decode frame: {error}")
        if not self.stop.is_set():
            self.after(30, self._show_frame)

    def close(self) -> None:
        self.stop.set()
        self.video_ready.clear()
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
    if not re.fullmatch(r"[0-9a-fA-F]{16}", args.token) or int(args.token, 16) == 0:
        parser.error("token must be 16 nonzero hex digits")
    if not all(1 <= port <= 65535 for port in (args.video_port, args.pad_port, args.audio_port)):
        parser.error("ports must be 1..65535")
    try:
        from PIL import Image, ImageTk  # noqa: F401 - fail before opening an unusable guest window
    except ImportError:
        parser.error("Pillow is required for guest video (python -m pip install pillow)")
    LanClient(args.host, args.video_port, args.pad_port, args.audio_port, args.token, args.slot).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
