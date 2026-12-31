import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from online_coop import online_address


def test_guest_requires_connected_known_peer():
    state = {"BackendState": "Running", "TailscaleIPs": ["fd00::1", "100.90.1.2"],
             "Peer": {"a": {"Online": True, "TailscaleIPs": ["100.90.2.1"]}}}
    with patch("online_coop.subprocess.run", side_effect=lambda *a, **kw:
               SimpleNamespace(stdout=json.dumps(state))):
        assert online_address("100.90.2.1") == "100.90.1.2"
        with pytest.raises(ValueError):
            online_address("192.168.1.5")
        state["Peer"]["a"]["Online"] = False
        with pytest.raises(ValueError):
            online_address("100.90.2.1")
        state["BackendState"] = "Stopped"
        with pytest.raises(ValueError):
            online_address()


def test_online_session_uses_same_interface_for_all_channels():
    import lan_session
    with patch("online_coop.online_address", return_value="127.0.0.1"), \
         patch("lan_session.launch_game") as game, \
         patch("lan_session.open_video_listener", wraps=lan_session.open_video_listener) as video, \
         patch("lan_session.open_audio_sockets", wraps=lan_session.open_audio_sockets) as audio:
        session = lan_session.launch_lan_host(Path("game.exe"), {}, online=True,
                                              pad_port=41701, video_port=41702,
                                              audio_port=41703, audio_ingest_port=41704)
        try:
            assert session.online_ip == "127.0.0.1"
            assert video.call_args.args[0] == audio.call_args.args[0] == session.online_ip
            assert game.call_args.kwargs["pad_bind"] == session.online_ip
        finally:
            session.stop_streams()
