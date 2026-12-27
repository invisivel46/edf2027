from pathlib import Path
import socket
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_session import join_command, launch_lan_host


def test_join_command_contains_ports_and_session_token():
    command = join_command("192.168.1.20", "0123456789abcdef", 42001, 42002, 42003)
    assert "192.168.1.20" in command
    assert "--token 0123456789abcdef" in command
    assert "--pad-port 42001" in command
    assert "--video-port 42002" in command
    assert "--audio-port 42003" in command
    with pytest.raises(ValueError):
        join_command("not-an-ip", "0123456789abcdef")


def test_host_starts_streams_and_passes_audio_port_to_game():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        probe.listen(1)
        probe.settimeout(0.5)
        with patch("lan_session.open_video_listener", return_value=probe), \
             patch("lan_session.launch_game") as launch:
            session = launch_lan_host(Path("edf2027.exe"), {"game_data_root": Path("game")},
                                      bind="127.0.0.1", token="0123456789abcdef")
            try:
                assert session.video_thread.is_alive()
                assert session.audio_thread.is_alive()
                assert launch.call_args.args[2] == {
                    "edf_net_pad_port": "34817", "edf_net_pad_token": "0123456789abcdef",
                    "edf_net_audio_port": "34819"}
            finally:
                session.stop_streams()
            assert not session.video_thread.is_alive()
            assert not session.audio_thread.is_alive()
