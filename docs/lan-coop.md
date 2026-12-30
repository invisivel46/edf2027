# Online and LAN co-op

## Play across the internet

Both players need Tailscale running and connected. Make the host PC available to the
guest through device sharing or a shared private network. Use a rebuilt game on the
host and the Python dependencies listed below. Keep the game ports off the public internet.

1. Open **Mod loader** in Map Lab. Choose your game folder, executable and optional mods.
2. Click **Host online**. Send the copied invitation privately to player two.
3. On the other PC, choose **Join online**, paste the invite, pick an XInput slot and join.
4. Choose **Cooperative Play** on the host. Press Start on the guest controller when prompted.
5. Use **F4** on the guest to switch between the whole menu and the right half of the game.
   **F11** toggles fullscreen.

The online host binds all three game channels to its Tailscale IPv4 address. The guest
checks that the invited host is an online peer. Network rules must allow the TCP and
UDP ports below between those two devices. No matchmaking server is involved.

## How co-op works

This prototype sends a remote controller to guest player 2 and streams the
host's EDF2027 window and game audio to the remote PC. It uses the game's existing multi-pad
input path; the simulation runs on the host. The game renders two side-by-side
views in Cooperative Play. The guest can crop the shared feed to player two.

## Host

Build EDF2027 from this source tree; the published `0.3.1-beta` build predates
the network input hook. Host-only changes can use the checked-in codegen build
mode in [building.md](building.md). For the easiest setup, open Map Lab's **Mod
loader** (or run `python tools/mod_loader_ui.py`), choose the extracted game
folder and the rebuilt `edf2027.exe`, then click **Host LAN co-op**. Select mods
first if both players should use a custom map. The loader generates a fresh
session token, starts the video and audio hosts, launches the game, and copies the guest
join command to the clipboard. The host invite window lists likely local IPv4
addresses; choose or type the address the second PC can reach, then choose
**Copy invite** again. Clicking **Host LAN co-op** while the session is running
reopens that invite window. With no mods selected it uses the extracted game
folder directly. Both streams stop when the game exits. Keep the loader
process open while playing.

For manual setup, start the new executable with:

```powershell
edf2027.exe --game_data_root="E:/path/to/extracted" --edf_net_pad_port=34817 --edf_net_pad_token=0123456789abcdef --edf_net_audio_port=34819
```

Start video sharing in a second terminal on the host:

```powershell
python tools/lan_video.py --port 34818 --token 0123456789abcdef
```

Start the audio relay in a third terminal:

```powershell
python tools/lan_audio.py --port 34820 --ingest-port 34819 --token 0123456789abcdef
```

The relay receives game audio on localhost UDP 34819 and serves an authenticated
guest stream on TCP 34820. The native
game sends only its mixed audio to the local relay; no system audio is captured.

Allow TCP 34818 and 34820 and UDP 34817 on the local firewall. UDP 34819 is
bound to localhost only. The host needs Python,
Pillow and pywin32 for window capture (`python -m pip install pillow pywin32`).
Use a fresh random 16 digit hex token
per session, for example `python -c "import secrets; print(secrets.token_hex(8))"`.
The port and token are launch-only options and are omitted from saved settings.
Check the host address in the invite if this PC has multiple network adapters.

## Client

Connect an XInput-compatible controller to the second PC. Open the mod loader
(`python tools/mod_loader_ui.py`) and click **Join LAN co-op**. Paste the complete
join command copied by the host, choose the controller slot, then click **Join**.
The guest client opens its own video and audio window. The invitation is used
for that session and is not saved in loader preferences.
The window reports **Video**, **Audio**, and **Controller** separately. Video
and audio reconnect if the host stream closes and returns; player 2 input is
sent only after the guest receives a video frame. If the chosen XInput slot has
no controller, the Controller line says which slot to connect. Closing the
guest window stops all three channels.

The command-line client is also available:

```powershell
python tools/lan_client.py 192.168.1.10 --token 0123456789abcdef
```

Replace `192.168.1.10` with the host's LAN IP and use the same token. The client
needs Python, Pillow and sounddevice (`python -m pip install pillow sounddevice`).
`--slot 0` uses its first XInput controller; slots 1–3 are available.
`--video-port`, `--audio-port` and `--pad-port` select nondefault ports.

Connect the client before choosing a game mode on the host. On the host choose
**New Game → Cooperative Play**. When the game says “Press START on Player 2's
Xbox 360 Controller,” press Start on the client's controller once. Then choose
Mission 1 and its difficulty on the host. The second player must remain
connected during play. The same join path also works with a local second
controller when the LAN client is not running.

The game hook uses the newest valid player 2 packet received in the last
500 ms. Invalid token, malformed, old and oversized packets are ignored. With
no fresh packet it falls back to local player 2 input. The host's existing
controller remapping and menu input routing still run after the remote state is
inserted. After the 500 ms timeout, a client that restarts with sequence zero
can reconnect using the same session token.

Map Lab `waitnear` and `whennear` zones check every live player object, so either
co-op player can trigger a custom map wave. This native change builds; a targeted
two-player game check could not navigate into a mission on the locked desktop,
so that trigger path still needs an in-game playtest.

## Current limits

- LAN video is JPEG at 15 FPS by default. Audio is uncompressed 48 kHz stereo
  PCM; expect roughly 1.5 Mbit/s plus framing and network overhead.
- The video, audio and input channels are not encrypted. Keep them on a trusted LAN;
  this build does not provide internet matchmaking or secure internet hosting.
- A rebuilt executable was tested against extracted game assets on 2026-12-27.
  An authenticated synthetic player 2 stream pressed Start at the game's
  Cooperative Play prompt. Mission 1 reached gameplay with two soldiers and
  two side-by-side player views. The log is
  `out/native-bridge-run/binding-validation-20261227-024511-594ec411/game.log`.
  A two-PC session with an actual second controller and the video client still
  needs a playtest.
- The wire protocol, Windows UDP receiver on loopback, screenshot capture,
  video authentication, audio authentication, and frame streaming have independent tests. The
  published build's actual Direct3D window was captured successfully with the
  video host method. The new mod-loader host path was also smoke-tested locally
  with the rebuilt executable: it launched the game, authenticated a loopback
  video client, delivered a JPEG frame, and stopped the server after game exit.
- A local game run delivered 3,000 PCM frames through the authenticated audio
  relay; 1,551 contained nonzero samples. No host system audio was recorded.
- A combined loopback run launched the staged City Ambush map through the LAN
  host, connected authenticated video and audio clients, and sent remote player
  2 input throughout Cooperative Play. Mission 1 reached split-screen gameplay
  with two live player objects. The client received 4,431 JPEG frames and
  56,048 PCM frames. The custom mission script spawned two ant waves and a
  spider wave with zero creation failures before the 300-second test deadline.
  Evidence is in `out/map-lab-runtime/lan-city-delayed/game.log` and
  `out/map-lab-runtime/lan-city-delayed/snap-280.jpg` (local, ignored artifacts).
  The final UFO wave was not reached before that deadline; it was verified in
  a separate staged single-player run. A two-PC session with a physical guest
  controller and the guest window still needs a playtest.
- For map mods, both players view the host's game and its staged assets. The
  client does not need a second copy of the game for this prototype.
