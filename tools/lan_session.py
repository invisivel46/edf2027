"""Launch a LAN co-op host with one token for player-2 input and video."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from pathlib import Path
import secrets
import socket
import threading

from game_launch import launch_game
from lan_video import open_video_listener, serve_video


def lan_address() -> str:
    """Best local IPv4 guess for the join instructions; the host can edit it."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
            if ipaddress.ip_address(address).is_private:
                return address
    except OSError:
        pass
    try:
        candidates = socket.gethostbyname_ex(socket.gethostname())[2]
        return next((address for address in candidates if ipaddress.ip_address(address).is_private),
                    candidates[0] if candidates else "127.0.0.1")
    except OSError:
        return "127.0.0.1"


def join_command(address: str, token: str, pad_port: int = 34817, video_port: int = 34818) -> str:
    ipaddress.IPv4Address(address)
    if len(token) != 16 or int(token, 16) == 0 or not 1 <= pad_port <= 65535 or not 1 <= video_port <= 65535:
        raise ValueError("invalid LAN join details")
    return (f"python tools/lan_client.py {address} --token {token} "
            f"--pad-port {pad_port} --video-port {video_port}")


@dataclass
class LanHostSession:
    process: object
    token: str
    pad_port: int
    video_port: int
    stop_event: threading.Event
    video_thread: threading.Thread

    def stop_video(self) -> None:
        self.stop_event.set()
        self.video_thread.join(timeout=3)


def launch_lan_host(executable: Path, paths: dict[str, Path],
                    pad_port: int = 34817, video_port: int = 34818,
                    bind: str = "0.0.0.0", token: str | None = None) -> LanHostSession:
    if not 1 <= pad_port <= 65535 or not 1 <= video_port <= 65535 or pad_port == video_port:
        raise ValueError("LAN ports must be distinct and within 1..65535")
    token = token or secrets.token_hex(8)
    if len(token) != 16 or int(token, 16) == 0:
        raise ValueError("LAN token must be 16 nonzero hex digits")
    listener = open_video_listener(bind, video_port)
    stop_event = threading.Event()
    video_thread = threading.Thread(
        target=serve_video,
        args=(bind, video_port, token),
        kwargs={"stop_event": stop_event, "listener": listener}, daemon=False)
    video_thread.start()
    try:
        process = launch_game(executable, paths, {
            "edf_net_pad_port": str(pad_port), "edf_net_pad_token": token})
    except BaseException:
        stop_event.set()
        video_thread.join(timeout=3)
        raise
    return LanHostSession(process, token, pad_port, video_port, stop_event, video_thread)
