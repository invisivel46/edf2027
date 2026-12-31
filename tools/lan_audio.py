"""Relay EDF2027's game-only PCM frames from localhost UDP to one authenticated LAN guest."""

from __future__ import annotations

import hmac
import queue
import socket
import struct
import threading

from lan_video import recv_exact

SAMPLE_RATE = 48000
CHANNELS = 2
FRAME_BYTES = 256 * CHANNELS * 2
DATAGRAM_BYTES = 4 + FRAME_BYTES


def open_audio_sockets(bind: str, port: int, ingest_port: int) -> tuple[socket.socket, socket.socket]:
    if not 1 <= port <= 65535 or not 1 <= ingest_port <= 65535 or port == ingest_port:
        raise ValueError("invalid audio ports")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ingest = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((bind, port))
        listener.listen(1)
        listener.settimeout(0.5)
        ingest.bind(("127.0.0.1", ingest_port))
        ingest.settimeout(0.2)
        return listener, ingest
    except BaseException:
        listener.close()
        ingest.close()
        raise


def _receive_audio(ingest: socket.socket, frames: queue.Queue[bytes], stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            packet, _ = ingest.recvfrom(DATAGRAM_BYTES + 1)
        except socket.timeout:
            continue
        except OSError:
            break
        if len(packet) != DATAGRAM_BYTES:
            continue
        if frames.full():
            try:
                frames.get_nowait()
            except queue.Empty:
                pass
        frames.put_nowait(packet[4:])


def serve_audio(bind: str, port: int, ingest_port: int, token: str,
                stop_event: threading.Event | None = None,
                sockets: tuple[socket.socket, socket.socket] | None = None) -> None:
    if sockets is None:
        sockets = open_audio_sockets(bind, port, ingest_port)
    stop = stop_event or threading.Event()
    frames: queue.Queue[bytes] = queue.Queue(maxsize=16)
    listener, ingest = sockets
    with listener, ingest:
        receiver = threading.Thread(target=_receive_audio, args=(ingest, frames, stop), daemon=True)
        receiver.start()
        try:
            while not stop.is_set():
                try:
                    connection, _ = listener.accept()
                except socket.timeout:
                    continue
                with connection:
                    try:
                        connection.settimeout(5)
                        presented = bytearray()
                        while len(presented) < 32 and not presented.endswith(b"\n"):
                            presented.extend(recv_exact(connection, 1))
                        if not hmac.compare_digest(bytes(presented).strip(), token.encode("ascii")):
                            continue
                        connection.sendall(b"OK\n")
                        connection.settimeout(0.5)
                        while not stop.is_set():
                            try:
                                frame = frames.get(timeout=0.2)
                            except queue.Empty:
                                continue
                            connection.sendall(struct.pack("<I", len(frame)) + frame)
                    except (OSError, EOFError):
                        pass
        finally:
            stop.set()
            receiver.join(timeout=1)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=34820)
    parser.add_argument("--ingest-port", type=int, default=34819)
    parser.add_argument("--token", required=True)
    args = parser.parse_args()
    try:
        if len(args.token) != 16 or int(args.token, 16) == 0:
            raise ValueError
    except ValueError:
        parser.error("token must be 16 nonzero hex digits")
    serve_audio(args.bind, args.port, args.ingest_port, args.token)
