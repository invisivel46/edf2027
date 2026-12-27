import gc
from pathlib import Path
import sys
from unittest.mock import patch

import pytest
import tkinter as tk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_client import LanClient


def test_guest_reports_streams_separately_and_gates_controller():
    try:
        with patch("lan_client.threading.Thread"):
            client = LanClient("127.0.0.1", 34818, 34817, 34820, "0123456789abcdef", 0)
    except tk.TclError as error:
        if any(part in str(error).lower() for part in
               ("display", "tcl_findlibrary", "usable tk.tcl")):
            pytest.skip(f"Tk unavailable: {error}")
        raise
    client.withdraw()
    try:
        client._report("video", "Streaming", True)
        client._report("audio", "Unavailable")
        client._report("controller", "Sending player 2 input")
        client._poll_events()
        assert client.video_ready.is_set()
        assert client.video_status.get() == "Video: Streaming"
        assert client.audio_status.get() == "Audio: Unavailable"
        assert client.pad_status.get() == "Controller: Sending player 2 input"
        client._report("video", "Disconnected", False)
        assert not client.video_ready.is_set()
    finally:
        client.close()
        del client
        gc.collect()
