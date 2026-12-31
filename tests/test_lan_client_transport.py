import socket
import struct
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_audio import FRAME_BYTES
from lan_client_transport import receive_audio, receive_video
from lan_video import recv_exact, send_frame


TOKEN = "0123456789abcdef"


def _listener():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    listener.settimeout(3)
    return listener


def _run_reconnect(receiver, send_payload):
    stop = threading.Event()
    frames = []
    statuses = []
    with _listener() as listener:
        port = listener.getsockname()[1]

        def serve():
            for index in (1, 2):
                with listener.accept()[0] as connection:
                    connection.settimeout(3)
                    assert recv_exact(connection, 17) == TOKEN.encode("ascii") + b"\n"
                    connection.sendall(b"OK\n")
                    send_payload(connection, index)

        def collect(data):
            frames.append(data)
            if len(frames) == 2:
                stop.set()

        server = threading.Thread(target=serve, daemon=True)
        client = threading.Thread(target=receiver, args=("127.0.0.1", port, TOKEN, stop, collect,
                                                        statuses.append, .01), daemon=True)
        server.start()
        client.start()
        client.join(4)
        stop.set()
        server.join(4)
        assert not client.is_alive()
        assert not server.is_alive()
    return frames, statuses


def test_video_reconnects_after_host_stream_closes():
    statuses = []

    def receiver(host, port, token, stop, collect, capture_status, retry):
        receive_video(host, port, token, stop, collect,
                      lambda ready, text: (statuses.append((ready, text)), capture_status(text)), retry)

    frames, _ = _run_reconnect(receiver, lambda connection, index: send_frame(
        connection, f"jpeg{index}".encode()))
    assert frames == [b"jpeg1", b"jpeg2"]
    assert sum(ready for ready, _ in statuses) == 2
    assert any("reconnecting" in text for _, text in statuses)


def test_audio_reconnects_after_host_stream_closes():
    frames, statuses = _run_reconnect(receive_audio, lambda connection, index: connection.sendall(
        struct.pack("<I", FRAME_BYTES) + bytes((index,)) * FRAME_BYTES))
    assert frames == [bytes((1,)) * FRAME_BYTES, bytes((2,)) * FRAME_BYTES]
    assert statuses.count("Streaming") == 2
    assert any("reconnecting" in text for text in statuses)
