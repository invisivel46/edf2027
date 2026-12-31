from pathlib import Path
import socket
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_audio import DATAGRAM_BYTES, FRAME_BYTES, open_audio_sockets, serve_audio
from lan_video import recv_exact


def test_audio_relay_authenticates_and_delivers_game_frame():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        ingest_port = probe.getsockname()[1]
    sockets = open_audio_sockets("127.0.0.1", port, ingest_port)
    stop = threading.Event()
    server = threading.Thread(target=serve_audio,
                              args=("127.0.0.1", port, ingest_port, "0123456789abcdef"),
                              kwargs={"stop_event": stop, "sockets": sockets})
    server.start()
    try:
        with socket.create_connection(("127.0.0.1", port)) as guest:
            guest.settimeout(2)
            guest.sendall(b"wrong\n")
            assert guest.recv(3) == b""
        with socket.create_connection(("127.0.0.1", port)) as guest:
            guest.settimeout(2)
            guest.sendall(b"0123456789abcdef\n")
            assert recv_exact(guest, 3) == b"OK\n"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game:
                frame = bytes(i % 256 for i in range(FRAME_BYTES))
                packet = b"\x01\x00\x00\x00" + frame
                assert len(packet) == DATAGRAM_BYTES
                game.sendto(packet, ("127.0.0.1", ingest_port))
            assert int.from_bytes(recv_exact(guest, 4), "little") == FRAME_BYTES
            assert recv_exact(guest, FRAME_BYTES) == frame
    finally:
        stop.set()
        server.join(timeout=3)
        assert not server.is_alive()
