from pathlib import Path
import socket
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from lan_session import LanJoinDetails, join_command, lan_addresses, launch_lan_host, parse_join_command


def test_join_command_contains_ports_and_session_token():
    command = join_command("192.168.1.20", "0123456789abcdef", 42001, 42002, 42003)
    assert "192.168.1.20" in command
    assert "--token 0123456789abcdef" in command
    assert "--pad-port 42001" in command
    assert "--video-port 42002" in command
    assert "--audio-port 42003" in command
    with pytest.raises(ValueError):
        join_command("not-an-ip", "0123456789abcdef")


def test_lan_addresses_puts_default_route_first_and_skips_loopback():
    with patch("lan_session.socket.socket") as socket_factory, \
         patch("lan_session.socket.gethostbyname_ex", return_value=("pc", [], [
             "127.0.0.1", "10.0.0.4", "192.168.1.20", "169.254.2.3"])):
        socket_factory.return_value.__enter__.return_value.getsockname.return_value = ("192.168.1.20", 1234)
        assert lan_addresses() == ("192.168.1.20", "10.0.0.4")


def test_host_invite_round_trips_into_guest_connection_details():
    invite = join_command("192.168.1.20", "0123456789abcdef", 42001, 42002, 42003)
    assert parse_join_command(invite) == LanJoinDetails(
        "192.168.1.20", "0123456789abcdef", 42001, 42002, 42003)


@pytest.mark.parametrize("invite", [
    "python tools/lan_client.py 192.168.1.20 --token 0123456789abcdef;calc",
    "python tools/lan_client.py 192.168.1.20 --token 0123456789abcdef --pad-port 1 --pad-port 2",
    "python tools/lan_client.py 192.168.1.20 --token 0123456789abcdef --video-port 34817",
    "python tools/lan_client.py 192.168.1.20 --token 0123456789abcdef --mystery 1",
    "python tools/lan_client.py 192.168.1.20 --token not-hex-digits!!",
    "powershell tools/lan_client.py 192.168.1.20 --token 0123456789abcdef",
])
def test_guest_rejects_invalid_or_unsafe_invitation(invite):
    with pytest.raises(ValueError, match="complete LAN join command"):
        parse_join_command(invite)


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
