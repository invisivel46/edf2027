import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_video import encode_frame, recv_exact, recv_frame, send_frame, serve_client

try:
    from PIL import Image
except ImportError:
    Image = None


@unittest.skipIf(Image is None, "Pillow not installed")
class LanVideoTests(unittest.TestCase):
    def test_jpeg_frame_over_length_framed_socket(self):
        frame = encode_frame(Image.new("RGB", (160, 90), "red"))
        left, right = socket.socketpair()
        with left, right:
            send_frame(left, frame)
            self.assertEqual(recv_frame(right), frame)
        self.assertTrue(frame.startswith(b"\xff\xd8"))

    def test_client_authentication_and_video_stream(self):
        left, right = socket.socketpair()
        results = []
        frames = [Image.new("RGB", (160, 90), "blue")]

        def capture():
            if frames:
                return frames.pop()
            raise RuntimeError("game closed")

        with left, right:
            worker = threading.Thread(target=lambda: results.append(
                serve_client(left, "0123456789abcdef", 60, capture)))
            worker.start()
            right.sendall(b"0123456789abcdef\n")
            self.assertEqual(recv_exact(right, 3), b"OK\n")
            self.assertTrue(recv_frame(right).startswith(b"\xff\xd8"))
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
        self.assertEqual(results, [True])

    def test_rejects_wrong_video_token(self):
        left, right = socket.socketpair()
        results = []
        with left, right:
            worker = threading.Thread(target=lambda: results.append(
                serve_client(left, "0123456789abcdef")))
            worker.start()
            right.sendall(b"wrong\n")
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
        self.assertEqual(results, [False])

    def test_guest_can_connect_before_game_window_appears(self):
        left, right = socket.socketpair()
        results = []
        images = [Image.new("RGB", (160, 90), "green")]
        attempts = 0

        def capture():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("EDF2027 window not found")
            if images:
                return images.pop()
            raise RuntimeError("game closed")

        with left, right:
            worker = threading.Thread(target=lambda: results.append(
                serve_client(left, "0123456789abcdef", 60, capture)))
            worker.start()
            right.sendall(b"0123456789abcdef\n")
            self.assertEqual(recv_exact(right, 3), b"OK\n")
            self.assertTrue(recv_frame(right).startswith(b"\xff\xd8"))
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
        self.assertGreaterEqual(attempts, 2)
        self.assertEqual(results, [True])


if __name__ == "__main__":
    unittest.main()
