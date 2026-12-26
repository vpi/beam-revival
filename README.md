# beam-revival

A local, cloud-free control stack for the Suitable Technologies **Beam+** telepresence robot,
whose cloud service is gone.

<p align="center">
  <img src="docs/images/robot-with-phone.jpg" alt="The Beam+ running beam-revival, with an optional Android phone mounted on its stem as a touch panel and rear camera, and the optional robot arm folded along the stem" height="420">
  &nbsp;
  <img src="docs/images/robot-side.jpg" alt="The robot from the side, with the arm reaching out from the stem" height="420">
  &nbsp;
  <img src="docs/images/drivers-view.jpg" alt="The driving page: head camera, floor camera inset, rear view from the phone, joystick, STOP button and robot status" height="420">
  <br>
  <sub>The robot with the optional phone panel and arm (front, and from the side with the arm out), and the driving page: head camera, floor camera (bottom right), rear view from the phone (top right).</sub>
</p>

> **Unofficial hobby project.** Not affiliated with, endorsed by or supported by Suitable Technologies,
> Blue Ocean Robotics, GoBe Robots or Awabot. "Beam" and "Beam+" are their trademarks. This repository
> contains no Beam software, firmware or disk images. The motor-board protocol notes in
> `docs/motor-protocol.md` describe how to talk to the hardware, for interoperability with robots people
> already own. Use at your own risk: a robot that moves can hurt people, pets and itself. Test with the
> wheels off the ground, and never leave the AI driving unsupervised.

## What works

Tested on a real Beam+ (October 2026), running from a USB stick, with the robot's own disk untouched:

- **Driving** from a browser on your laptop or phone: keyboard, on-screen joystick or a standard gamepad
  (left stick forward and back, right stick to turn, B for E-STOP), with a dead-man stop, E-STOP, and
  speed limits
- **Live video** from the head and floor cameras, and **two-way audio**: hear the room through the
  robot's microphone, and talk through its speaker. The robot's screen shows who is connected (names from
  Tailscale) and plays your voice when you Talk, but not your video
- **Charging** on the original dock, and **remote access** from anywhere through Tailscale, with
  nothing exposed to the internet
- **Sleep mode**, by button or on a nightly schedule: cameras, microphone and screen off, and woken
  remotely from the driving page
- Optional **phone panel**: a spare Android phone on the robot becomes a touch screen for people in
  the room, a rear camera with a light, and a "Call owner" button ([docs/phone.md](docs/phone.md))
- Optional **sensors**: a 2D lidar, a low ultrasonic distance sensor and an 8x8 distance sensor give the
  driving page a live top view of the surroundings and an **obstacle stop** that slows down and stops
  forward driving before it hits something 5 cm or taller, and drives over mats, thresholds and flat rugs
  ([docs/sensors.md](docs/sensors.md))
- Optional, experimental **robot arm** (Waveshare RoArm-M2-S on the stand): an Arm card on the driving page
  (hold to move each joint, Stow, a light, the arm camera's view), gestures you can teach it, and "hey Rocky,
  wave"; the robot drives only with the arm stowed, and any person's input stops an AI move
  ([docs/arm.md](docs/arm.md))
- Experimental, on a separate Linux computer (the "brain"): **face recognition** with spoken greetings
  ([docs/brain.md](docs/brain.md)), and **Rocky**, a personality with an animated face on the robot screen
  who answers out loud, typed to by drivers or spoken to in the room with "hey Rocky" (or a wave); he looks
  through the cameras when asked and can switch Home Assistant lights
  ([docs/rocky.md](docs/rocky.md)). Both tried on a Beam+. AI driving so far only in the simulator
  ([docs/ai-driving.md](docs/ai-driving.md))

Not tested: the BeamPro (it uses the same motor board protocol, so it may work).

## Quick start

### You need

- A **Beam+** with a working battery. Ours was dead after years in storage; a standard 12 V 18 Ah
  sealed lead-acid battery (ML18-12) replaced it.
- A **USB stick**, 16 GB or more, and a **USB keyboard** (only to pick the boot device).
- A **Linux machine** to build the image: Ubuntu 24.04+ or Debian 12+, real or a virtual machine,
  with 15 GB free. Building takes about 20 minutes.
- Your **Wi-Fi** name and password.
- A free **[Tailscale](https://tailscale.com)** account, to drive from your devices over HTTPS
  (recommended; plain home-network access is possible too).
- Something to put the robot **on blocks**, so its wheels are off the ground for the first tests.

### Steps

All in [docs/robot-usb.md](docs/robot-usb.md), step by step:

1. **Build the image** on the Linux machine: install a few packages, clone this repo, run
   `sudo image/build-image.sh`.
2. **Write it to the USB stick**, with Rufus on Windows or `dd` on Linux.
3. **Fill in `beam.conf`** on the stick (it shows up as a drive called BEAMCONFIG): your Wi-Fi,
   and optionally a Tailscale auth key and a lower top speed.
4. **Boot the robot from the stick**, wheels off the ground. Tap the boot-menu key while it powers on: **F7** on our Beam+.
   The robot's screen shows a Tailscale login link (unless you gave an auth key), then the address
   to drive it from.
5. **Drive.** Open that address, check the wheels turn the right way, then put it on the floor and
   drive slowly.

The robot's own software is untouched: take the stick out and it boots Beam's original system again.

### Why there's no ready-made image to download

You build the stick yourself from this repository. That takes about 20 minutes, and it means you can
see exactly what ends up on your robot: one readable script (`image/build-image.sh`), this project's
code, and packages fetched from Debian's and Tailscale's official servers. The image then contains only
your own SSH key and settings. A ready-made image would ask you to trust a large file from a stranger,
which nobody can practically inspect, on a device with cameras and a microphone in your home.

**No robot?** You can try the driving page against the simulator (see
[Run it against the simulator](#run-it-against-the-simulator)).

## Features: core and optional

The USB image always contains the core. Optional features are switched on in `beam.conf`, so the
default stick is the bare minimum; nothing extra runs unless you enable it.

| Feature | Status | Needs | How to enable |
|---|---|---|---|
| Driving, live video, two-way audio, charging, remote access | **core**, tested on a Beam+ | the robot, Wi-Fi, Tailscale (recommended) | always on |
| Sleep mode (button) | **core**, tested | – | always available |
| Nightly sleep schedule | optional, tested | – | `SLEEP_HOURS`, `TIMEZONE` in `beam.conf` |
| Phone panel: touch screen for people in the room, rear camera and light, Call owner | optional, tested | a spare Android phone (USB-C, Chrome) | plug it in, see [docs/phone.md](docs/phone.md) |
| Lidar (Surroundings view), ultrasonic and 8x8 distance sensors, obstacle stop | optional, tested on a Beam+ | Slamtec RPLIDAR C1; DFRobot A02YYUW with a CP2102 USB serial adapter; DFRobot SEN0628 8x8 (USB-C); a powered USB hub in the base | plug them in, see [docs/sensors.md](docs/sensors.md) |
| Face recognition and spoken greetings | **experimental**, tried on a Beam+ | a separate Linux computer (the "brain") | `BRAIN_KEY`, see [docs/brain.md](docs/brain.md) |
| Rocky: animated face, typed chat from drivers, "hey Rocky" or a wave in the room (only while nobody drives), sight when asked, Home Assistant control and home numbers (air, temperature, plants), facts he's asked to remember, a diary of his own trips, editable personality | **experimental**, tried on a Beam+ | the brain, an AI provider API key; optional Fish Audio key for his voice, optional Home Assistant | see [docs/rocky.md](docs/rocky.md) |
| Floor map from the lidar, docking from anywhere, named places ("hey Rocky, go to the kitchen") | **experimental**, tried on a Beam+ | the brain, the lidar, the phone panel (its rear camera docks), the printed dock marker sheet | see [docs/ai-driving.md](docs/ai-driving.md) |
| Robot arm: Arm card, arm camera, light, gestures (taught too), "hey Rocky, wave" | **experimental**, tried on a Beam+ | a Waveshare RoArm-M2-S on 12 V from the robot, USB to the head hub; optional Razer Kiyo Pro as the arm camera | `ARM_DEVICE` (and `LIDAR_DEVICE`), see [docs/arm.md](docs/arm.md) |
| AI driving | **experimental**, simulator only so far | the brain, plus an AI provider API key | see [docs/ai-driving.md](docs/ai-driving.md) |

## Versions

Releases are git tags (`v1.0`, `v1.1`…) with notes on GitHub's Releases page. **Use a release for a
robot you rely on**: `git checkout v1.8` before `sudo image/build-image.sh`. The latest code on `main`
is for trying new things. The driving page shows which version a robot runs (Link → Software).

A tip from our own setup: keep two sticks, a **stable** one built from a release, and a **lab** one
(`build-image.sh --variant lab`, robot name `beam-lab`) for new features. `scripts/deploy-robot.sh`
refuses to update a stable stick with anything but a clean release tag. It also installs any Debian
package a newer release needs (the list is `image/packages.txt`), so the robot must be online.

## What's in here

| Part | What it does |
|---|---|
| `beamctl/protocol.py` | The motor board wire protocol: commands, status packets, STM32 CRC. Spec in [docs/motor-protocol.md](docs/motor-protocol.md). |
| `beamctl/server.py` | **Motor server.** Runs on the robot, owns the motor board, and serves the driving page. Sends drive commands at 100 Hz, keeps the power watchdog refreshed, and enforces the safety rules. |
| `beamctl/lidar.py`, `beamctl/rangefinder.py` | Optional **sensors**: the lidar and the ultrasonic distance sensor, found by their USB adapters' names. They feed the Surroundings view and the obstacle stop. See [docs/sensors.md](docs/sensors.md). |
| `beamctl/sim.py` | **Simulator.** A fake motor board on a pseudo-terminal, so everything can be developed without the robot. |
| `beamctl/web/index.html` | **Driving page.** Live video from both cameras, robot audio, Talk, keyboard (WASD/arrows), on-screen joystick, gamepad, e-stop, telemetry. Works on phones. |
| `beamctl/web/robot.html` | **Robot screen.** Runs in a full-screen browser on the robot. Captures the cameras and microphone, plays the driver's voice, shows a friendly face. |
| `beamctl/signaling.py` | Relays WebRTC connection setup between the robot screen and driving pages. No media passes through the server. |
| `tests/` | Protocol unit tests, plus integration tests that run the real server against the simulator, and signaling tests. |
| `image/` | **Robot USB stick.** Builds a bootable Debian image that starts the server, robot screen and Tailscale on boot, in two variants: stable and lab (experimental). See [docs/robot-usb.md](docs/robot-usb.md). |
| `beambrain/`, `brain-host/` | **Brain (experimental).** Face recognition and spoken greetings, Rocky (personality, voice, speech recognition), AI driving, running on another computer. See [docs/brain.md](docs/brain.md) and [docs/rocky.md](docs/rocky.md). |

## How video and audio work

```
 Driving page (your laptop/phone)                    Robot
┌──────────────────────────────┐  WebRTC (direct, ┌──────────────────────────────┐
│ head + floor camera, robot   │◀── peer-to-peer)─│ robot.html in Chromium kiosk │
│ audio; your mic when Talk on │─────────────────▶│ cameras, mic, speaker, screen│
└──────────────┬───────────────┘                  └───────────────┬──────────────┘
               │  WebSocket: driving + connection setup           │
               └────────────────▶ beamctl.server ◀─────────────────┘
```

A browser on the robot handles the cameras and audio. That gives hardware video encoding and,
more importantly, **echo cancellation**: the robot's speaker sits next to its microphone, so
without it you'd hear yourself back. The server only relays the setup messages.

The robot page picks the head camera (`25a1:0006`) and floor camera (`25a1:0007`) by USB id. The
browser names both just "M034-WDR", so the server reads which is which from the system and tells the
page. Override with `/robot?head=<label text>&nav=<label text>` if needed.

With the optional phone panel, the phone sends its back camera to the robot page over your Wi-Fi,
and the robot passes it on to drivers as a third video: drivers away from home can't reach the
phone directly.

**Talk (your microphone) needs HTTPS.** Browsers only allow the microphone on secure pages.
Seeing and hearing the robot works over plain HTTP. Use Tailscale (below), or for LAN-only use
`scripts/make-cert.sh <robot-ip>` and start the server with
`--tls-cert certs/beam.crt --tls-key certs/beam.key` (accept the browser warning once).

## Remote access with Tailscale (recommended)

Tailscale gives you a private network between your own devices, and `tailscale serve` adds a
trusted HTTPS certificate. Together they let you drive from anywhere, with Talk working, and
nothing exposed to the public internet.

On the robot (or the dev VM):

```bash
# Install from Tailscale's official repo (see tailscale.com/download/linux), then:
sudo tailscale up --hostname=beam          # prints a link: open it and approve the device
sudo tailscale serve --bg --https=443 http://127.0.0.1:8080
```

Then open `https://beam.<your-tailnet>.ts.net/` on any device signed in to your Tailscale
account (phone app, laptop). The serve setting persists across reboots, and `sudo tailscale serve --https=443 off` removes it.

- Your tailnet needs MagicDNS and HTTPS certificates enabled (admin console → DNS).
- **Don't use `tailscale funnel`.** That publishes the page to the whole internet.
- Behind `tailscale serve`, every visitor reaches the server from 127.0.0.1. The server
  recognises the proxy headers and still refuses the robot-screen role to remote visitors.
  The robot's own kiosk keeps using `http://localhost:8080/robot`.
- Video goes peer-to-peer over Tailscale too. On networks that block direct connections,
  Tailscale relays it (DERP), which still works but adds some latency.

## Run it against the simulator

Needs Python 3.10+, `aiohttp`, NumPy and OpenCV (`sudo apt install python3-aiohttp python3-numpy python3-opencv`;
for tests also `python3-pytest python3-pytest-asyncio`). The simulator's virtual house needs NumPy to start, and
OpenCV for its camera pictures.

```bash
scripts/dev-run.sh          # starts the simulator + server on :8080
scripts/dev-run.sh stop
```

Open `http://<host>:8080/` and drive. For video without the robot, open
`http://<host>:8080/robot?test=1` in another tab: it streams moving test patterns and a beep
in place of the cameras. Logs are in `/tmp/beam-sim.log` and `/tmp/beam-server.log`.
Simulator options (`python3 -m beamctl.sim --help`) can inject corrupted or dropped replies. Its battery and
charger readings are made up for illustration, not measured on a Beam+.

```bash
python3 -m pytest -q        # the whole test suite takes several minutes
```

## Safety behaviour

- **Dead-man:** if the page stops sending for 0.5 s (tab closed, Wi-Fi dropout, lost focus), the target speed goes to 0. Beam's own software waited 5 s.
- **Releasing every control** sends an explicit stop. Disconnecting the page also stops the robot immediately.
- **E-stop:** the STOP button, `Space` or gamepad B. It stays latched until released on the page.
- **Limits and ramps:** 0.6 m/s by default (`--max-linear`, capped at the board's 1.0), 1.0 rad/s, and smooth acceleration with faster braking.
- **Obstacle stop** (with a lidar or the ultrasonic sensor): forward driving slows from 0.8 m and stops 0.25–0.3 m before an obstacle; backing up and turning stay free. A driver can switch it off for themselves only. See [docs/sensors.md](docs/sensors.md).
- **One driver at a time:** a second page gets "another driver has control" while the first is active.
- **Board link loss:** after 2 s of silence the server reopens the port and restarts from speed 0.
- **Power watchdog:** on opening the port the server immediately sends Beam's "power-cycle in 300 s" order and re-sends it every 5 s. Without this, the robot powers off within about 5 minutes of booting your own OS: the count runs from the last refresh the board received, so after a restart it can come sooner (see the spec, section 6).
- **No login of its own.** On the USB image, every user and device on your tailnet can watch and drive,
  including people you've shared the robot with; with `LAN_ACCESS=yes`, so can anyone on your home network
  (over plain http) unless `ACCESS_TOKEN` is set. Limit who reaches it with Tailscale's access controls
  (ACLs or grants), and/or set `ACCESS_TOKEN` in `beam.conf` so pages also need `?token=...` in the URL. A bare
  `beamctl.server` has no authentication at all: set `BEAM_TOKEN=SECRET` in its environment (better than `--token`,
  which any program on the machine can read) and open `http://robot:8080/?token=SECRET`
  for anything beyond your home LAN.

## Things that may surprise you on the real robot

- **On blocks the wheels twitch,** and turns keep going for a second or two after you let go. The motor
  board steers by its gyro, which can't work while the robot's body doesn't move. Judge only
  directions on blocks; on the floor it drives and stops cleanly.
- **Turns start slowly.** The board ramps up turning speed: hold the key rather than tapping it.
- **If the motor board isn't connected, the robot powers itself off within about 5 minutes of booting.**
  That's the board's own watchdog, which our server normally keeps refreshing. It counts from the last
  refresh, so after a restart the cut can come sooner. Check the small USB
  cable on the motor board in the base: lifting the robot's top can pull it loose.
- **Cameras appear a few seconds after the screen.** They need their firmware loaded at every
  power-on; the stick copies it from the robot's own disk the first time.
- **The two lights beside the floor camera are switched with the screen's panel power,** not by
  brightness. Sleep mode powers the display down, so they go off too. (You'll also see them blink
  when the screen changes resolution at boot.)
- **Blurry video usually means busy Wi-Fi.** Ours was on a crowded 2.4 GHz network: the picture fell
  to 320×240 at under 100 kbps, while on the same router's 5 GHz network it's a sharp 640×480 at
  about 1.7 Mbps. The robot's Wi-Fi card does 5 GHz; put that network's name in `beam.conf`. The robot's
  log (`journalctl -u beam-server | grep "video to a driver"`) shows what it actually sends.

What we learned about the hardware is in [docs/motor-protocol.md](docs/motor-protocol.md), section 8.

## Third-party components

**Included, with credit:** Rocky's face drawing (`beamctl/web/rocky-face.js`), its face pack and the
basis of his personality (`beambrain/rocky.py`) come from [desk-robot](https://github.com/cgro00/desk-robot)
by Casey, MIT License; the notice is in those files. So does his listening pipeline (`beambrain/ears.py`).
`beambrain/whisper_features.py` is vendored from [Smart Turn](https://github.com/pipecat-ai/smart-turn) (Daily,
BSD-2-Clause). Rocky is a character from Andy Weir's *Project Hail Mary*; this is fan work.

Nothing else below is bundled in this repository. Each is installed or downloaded separately and keeps
its own licence:

- Python packages: aiohttp, NumPy, OpenCV, pytest (installed from your distribution or PyPI)
- Face models **YuNet** and **SFace** from the [OpenCV model zoo](https://github.com/opencv/opencv_zoo),
  downloaded by `brain-host/install.sh`, pinned to a fixed revision and SHA-256 checked
- Speech recognition on the brain host: [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT)
  with the Whisper `small.en` model (MIT), [Silero VAD](https://github.com/snakers4/silero-vad) (MIT) and
  [Smart Turn](https://github.com/pipecat-ai/smart-turn) v3.2 (BSD-2-Clause); the models download once, pinned
  and checked
- Optional voice for Rocky: [Fish Audio](https://fish.audio) (a paid cloud service; bring your own key). The
  default voice is a community-made fan clone of the character, for personal use
- Text to speech: [Piper](https://github.com/OHF-Voice/piper1-gpl) (`piper-tts`, GPL-3.0) and its
  `en_US-lessac-medium` voice (see that voice's model card on Hugging Face), pinned and checked the same way, or `espeak-ng` as a fallback.
  They run as a separate, optional dependency of the brain.
- Robot USB image: Debian 13, Chromium, cage, PipeWire, Tailscale and the other Debian packages listed in
  `image/packages.txt`, fetched from their official repositories when you build the image
- AI models: any OpenAI-compatible provider. The bake-off was run on [Synthetic](https://synthetic.new).
  Bring your own API key; it's never stored in this repository.

## Licence

MIT (see `LICENSE`).
