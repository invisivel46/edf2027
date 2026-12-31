"""Send a Windows XInput controller to EDF2027's LAN player-2 input receiver."""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass
import socket
import struct
import time


@dataclass(frozen=True)
class PadState:
    buttons: int = 0
    left_trigger: int = 0
    right_trigger: int = 0
    lx: int = 0
    ly: int = 0
    rx: int = 0
    ry: int = 0


def pack_packet(sequence: int, token: int, pad: PadState) -> bytes:
    if not 0 < token <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("token must be a nonzero 16 digit hex value")
    return struct.pack("<4sBBHIQHBBhhhh", b"EDFP", 1, 1, 0, sequence & 0xFFFFFFFF,
                       token, pad.buttons, pad.left_trigger, pad.right_trigger,
                       pad.lx, pad.ly, pad.rx, pad.ry)


class XInputGamepad(ctypes.Structure):
    _fields_ = [("buttons", ctypes.c_ushort), ("left_trigger", ctypes.c_ubyte),
                ("right_trigger", ctypes.c_ubyte), ("lx", ctypes.c_short),
                ("ly", ctypes.c_short), ("rx", ctypes.c_short), ("ry", ctypes.c_short)]


class XInputState(ctypes.Structure):
    _fields_ = [("packet_number", ctypes.c_ulong), ("gamepad", XInputGamepad)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="LAN IP address of the PC running EDF2027")
    parser.add_argument("--port", type=int, default=34817)
    parser.add_argument("--token", required=True, help="same 16 hex digits passed to EDF2027")
    parser.add_argument("--slot", type=int, default=0, choices=range(4), metavar="0-3")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 or len(args.token) != 16:
        parser.error("port must be 1..65535 and token must be 16 hex digits")
    try:
        token = int(args.token, 16)
        if token == 0:
            raise ValueError
    except ValueError:
        parser.error("token must be 16 nonzero hex digits")
    try:
        xinput = ctypes.WinDLL("xinput1_4.dll")
    except (AttributeError, OSError) as error:
        parser.error(f"Windows XInput is required: {error}")
    xinput.XInputGetState.argtypes = [ctypes.c_ulong, ctypes.POINTER(XInputState)]
    xinput.XInputGetState.restype = ctypes.c_ulong
    destination = (args.host, args.port)
    sequence = 0
    connected = False
    print(f"Sending controller slot {args.slot} to {args.host}:{args.port}. Ctrl+C stops.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as transport:
        try:
            while True:
                state = XInputState()
                ok = xinput.XInputGetState(args.slot, ctypes.byref(state)) == 0
                if ok != connected:
                    print("Controller connected" if ok else "Waiting for controller...")
                    connected = ok
                if ok:
                    pad = state.gamepad
                    transport.sendto(pack_packet(sequence, token, PadState(
                        pad.buttons, pad.left_trigger, pad.right_trigger,
                        pad.lx, pad.ly, pad.rx, pad.ry)), destination)
                    sequence = (sequence + 1) & 0xFFFFFFFF
                time.sleep(1 / 60)
        except KeyboardInterrupt:
            print("Stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
