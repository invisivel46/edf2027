from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from game_launch import command_line


def test_path_values_keep_their_own_quotes():
    cmd = command_line(Path("C:/Program Files/EDF/edf2027.exe"), {
        "game_data_root": Path("E:/EDF Game/staged assets"),
        "edf_exec": Path("E:/EDF Game/startup.cfg"),
    })
    assert '--game_data_root="E:\\EDF Game\\staged assets"' in cmd
    assert '--edf_exec="E:\\EDF Game\\startup.cfg"' in cmd


def test_lan_flags_are_literal_and_validated():
    cmd = command_line(Path("edf2027.exe"), {}, {
        "edf_net_pad_port": "34817", "edf_net_pad_token": "0123456789abcdef"})
    assert "--edf_net_pad_port=34817" in cmd
    assert "--edf_net_pad_token=0123456789abcdef" in cmd
    with pytest.raises(ValueError):
        command_line(Path("edf2027.exe"), {}, {"edf_net_pad_token": "abc & calc"})
