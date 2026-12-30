"""Select only connected Tailscale interfaces and known online peers."""
import ipaddress
import json
import subprocess


def online_address(peer=None):
    try:
        result = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                                timeout=4, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        state = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ValueError("Open Tailscale on this PC and sign in, then retry.") from error
    network = ipaddress.IPv4Network("100.64.0.0/10")
    local = next((ip for ip in state.get("TailscaleIPs") or []
                  if ipaddress.ip_address(ip) in network), None)
    if state.get("BackendState") != "Running" or not local:
        raise ValueError("Connect Tailscale on both PCs and share the host PC with your friend, then retry.")
    if peer and not any(item.get("Online") and peer in (item.get("TailscaleIPs") or [])
                        for item in (state.get("Peer") or {}).values()):
        raise ValueError("The invited PC is not an online Tailscale peer. Check device sharing and the invite.")
    return local
