"""Beam+ motor server: owns the motor board, serves the driving page.

Safety rules, in order of precedence:
  1. E-stop (latched until released by the driver).
  2. Dead-man: no drive message for `deadman_s` -> target speed 0.
  3. Speed limits and acceleration ramps (server side, on top of the board's own).
  4. Board link loss -> stop commanding, reopen the port, and keep the power watchdog refreshed.

The board's "watchdog" is a delayed power-cycle order that Beam re-sent every 5 s
(see docs/motor-protocol.md section 6). We must keep refreshing it from the moment
the port opens, or the base power-cycles the robot ~5 minutes after boot.

Run:  python3 -m beamctl.server --device /dev/ttyACM0
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import fcntl
import json
import logging
import math
import os
import secrets
import struct
import subprocess
import time
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path

from aiohttp import WSMsgType, web

from . import protocol as p
from .arm import Arm, ArmController
from .lidar import Lidar
from .matrixtof import MatrixSensor
from .rangefinder import RangeSensors
from .serialport import SerialPort
from .signaling import MediaHub
from .sleep import Backlight, SleepManager
from .stall import StallWatch

log = logging.getLogger("beam.server")
WEB_DIR = Path(__file__).parent / "web"
try:        # written by build-image.sh / deploy-robot.sh: which release this robot runs
    VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
except OSError:
    VERSION = "development"


def system_powering_off() -> bool:
    """True while systemd is powering the computer off or halting it (not rebooting, not just stopping us)."""
    try:
        r = subprocess.run(["systemctl", "list-jobs", "--no-legend", "--plain"],
                           capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return False
    for line in r.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[1] in ("poweroff.target", "halt.target") and fields[2] == "start":
            return True
    return False


@dataclass
class Config:
    device: str = "/dev/ttyACM0"
    command_interval_s: float = 0.010          # Beam: config/st001/command_interval = 10 ms
    reply_timeout_s: float = 0.100             # Beam: 100 ms per velocity command
    watchdog_refresh_s: float = 5.0            # Beam: config/st001/watchdog_refresh_interval
    watchdog_delay_s: int = 300                # Beam: config/st001/watchdog_delay
    # On `poweroff` (not a reboot, not a server restart): tell the base to switch off this long after the
    # server stops, time enough for Linux to finish shutting down. 0 = leave the power-cycle armed instead.
    power_off_delay_s: int = 20
    # Per-boot key the robot screen and the phone panel add to their URL (beam-setup makes it): only they may
    # take the robot and panel roles, not just anything that reaches 127.0.0.1 (e.g. another app on the phone,
    # which reaches it through adb reverse). None: being local is enough (development).
    screen_key: str | None = None
    no_comm_reset_s: float = 2.0               # Beam: config/st001/no_comm_reset_timeout
    reopen_interval_s: float = 1.0
    deadman_s: float = 0.5                     # Beam used 5 s; much too long for a home
    max_linear: float = 0.6                    # m/s (Beam+ board limit is 1.0)
    max_angular: float = 1.0                   # rad/s
    linear_accel: float = 0.8                  # m/s^2
    linear_decel: float = 1.5                  # m/s^2 (stopping is allowed to be quicker)
    angular_accel: float = 2.5                 # rad/s^2
    tag_mode: str = "limiter"                  # limiter | board_time | zero | counter  (see docs section 7)
    gyro_mode: bool = True
    telemetry_hz: float = 10.0
    token: str | None = None
    # Shared secret for the "brain" (face recognition etc. on another machine). None = brain disabled.
    brain_key: str | None = None
    brain_fps: float = 3.0              # camera frames per second sent to the brain
    # Written by the robot image's setup scripts (Tailscale login link, addresses); shown on the robot screen.
    setup_file: str = "/run/beam/setup.json"
    # Sleep mode (beamctl/sleep.py): nightly window like "23:00-07:00" in local time, and the screen backlight
    # to switch off ("auto" = the first one in /sys/class/backlight; None = leave the screen alone).
    sleep_hours: str | None = None
    backlight: str | None = None
    sleep_state: str | None = None             # file that remembers sleep across restarts
    # The light in the base that shows charging: the board's "charging colour" (command 0x19), set on connect.
    # 0x0F00 is the green Beam showed (the board's colour values aren't plain RGB); 0 turns it off.
    light_color: int = 0x0F00
    # An ultrasonic distance sensor on a USB serial adapter (beamctl/rangefinder.py): its port, "auto" to find
    # it by the adapter's name, or None for none.
    range_device: str | None = "auto"
    # The 2D lidar (beamctl/lidar.py): port ("auto" = a CP2102N adapter, None = none), the slice the mast hides
    # (degrees clockwise from straight ahead), and degrees to add if its arrow doesn't point to the front.
    lidar_device: str | None = "auto"
    lidar_mask: str | None = "135-210"
    lidar_rotation: float = 0.0
    # The 8x8 matrix distance sensor (beamctl/matrixtof.py) on its own USB port: "auto", a port, or None for none.
    # Where it is: lens height above the floor, how far it points down, and how far behind the front edge it sits.
    # flip: "x" if its left and right come out swapped, "y" if upside down.
    matrix_device: str | None = "auto"
    matrix_height_m: float = 0.10
    matrix_tilt_deg: float = 0.0
    matrix_to_front_m: float = 0.0
    matrix_flip: str = ""
    # Obstacle stop: forward driving slows down from `obstacle_slow_m` and stops at `obstacle_stop_m` (gaps in
    # front of the robot's front edge). The lidar counts what's in the robot's path: `robot_half_width_m` either
    # side of its centre line, measured from `lidar_to_front_m` behind the front edge. The ultrasonic sensor is
    # at the front edge. With a sensor present but silent, or gone since it was seen (unplugged, a USB reset),
    # forward is held to `obstacle_blind_speed`.
    obstacle_stop: bool = True
    obstacle_stop_m: float = 0.15             # was 0.25: too cautious in a home (doorways, the laundry corner)
    obstacle_slow_m: float = 0.60             # was 0.80
    obstacle_blind_speed: float = 0.10
    robot_half_width_m: float = 0.18          # a Beam+ base is 31 cm wide (measured), plus 2.5 cm either side (was a
                                              # guessed 0.25: a wall it fits beside counted as 0 m ahead)
    lidar_to_front_m: float = 0.06       # measured on ours: its centre 6 cm behind the front edge
    lidar_side_m: float = 0.0            # where the lidar sits off the robot's centre line, + to its right (ours: 3 cm left)
    # The robot arm (beamctl/arm.py): its port by name (never looked for), or None for none. With an arm the
    # wheels turn only while it's stowed (slowly while where it is isn't known).
    arm_device: str | None = None
    arm_speed_deg: float = 20.0
    arm_unknown_angular: float = 0.5     # rad/s: turning while the arm's pose isn't known
    # Soft chords on the robot screen before Rocky speaks (ROCKY_CHORDS in beam.conf); off by default.
    rocky_chords: bool = False


OBSTACLE_MIN_SPEED = 0.03   # m/s: an obstacle-limited forward speed below this is a stop (no crawling at
                            # the line: a crawl pushed a flip-flop 15 cm, its near end out of view)

PRIORITY_BRAIN = 0          # autonomy: drives only while no human is driving
PRIORITY_HUMAN = 1          # a person on a driving page always wins
BRAIN_ARM_QUIET_S = 10.0    # the AI may move the arm only this long after a person last touched a control


@dataclass
class DriveState:
    target_linear: float = 0.0
    target_angular: float = 0.0
    last_input: float = -math.inf               # never: the first minute after boot isn't "someone driving"
    owner: object | None = None
    owner_priority: int = PRIORITY_HUMAN
    estop: bool = False
    estop_by: object | None = None              # the page that pressed STOP (None once it has left)
    estop_driver: object | None = None          # whoever was driving when it was pressed
    last_human_input: float = -math.inf         # a person's last drive or arm control (the AI's arm waits on it)


@dataclass
class LinkState:
    connected: bool = False
    last_reply: float = 0.0
    replies: int = 0
    timeouts: int = 0
    reconnects: int = 0
    last_error: str | None = None
    watchdog_last_refresh: float = 0.0
    status: p.Status | None = None
    commanded_linear: float = 0.0
    commanded_angular: float = 0.0


class MotorController:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.drive = DriveState()
        self.link = LinkState()
        self._reader = p.PacketReader()
        self._replies: asyncio.Queue[p.Status] = asyncio.Queue()
        self._port = SerialPort(cfg.device, self._on_data, self._on_lost)
        self._counter = 0
        self._task: asyncio.Task | None = None
        self._stopping = False
        self._light_pending = True               # (re)send the charging light colour at the next cycle
        self.sleep = SleepManager(cfg.sleep_hours, Backlight(cfg.backlight), cfg.sleep_state)
        # Ports one part of this server uses, so no other part opens them (the arm's first: it's never looked
        # for, and its USB chip is the lidar's).
        self.claimed: set[str] = set()
        self.arm: ArmController | None = None
        if cfg.arm_device:
            try:
                taught = (os.path.join(os.path.dirname(cfg.sleep_state), "arm-gestures.json")
                          if cfg.sleep_state else None)
                self.arm = ArmController(Arm(cfg.arm_device, self.claimed), speed_deg=cfg.arm_speed_deg,
                                         wheels_moving=lambda: not self.standing_still(), taught_file=taught)
            except ValueError as e:                  # never let a setting stop the motor server
                log.error("arm left out: %s", e)
        self._arm_parking: asyncio.Task | None = None
        self.range = self._range_sensors(cfg.range_device) if cfg.range_device else None
        self.lidar = (Lidar(cfg.lidar_device, cfg.lidar_mask, cfg.lidar_rotation,
                            should_spin=lambda: not self.sleep.asleep, claimed=self.claimed)
                      if cfg.lidar_device else None)
        floor_file = os.path.join(os.path.dirname(cfg.sleep_state), "matrix-floor.json") if cfg.sleep_state else None
        self.matrix = (MatrixSensor(cfg.matrix_device, cfg.matrix_height_m, cfg.matrix_tilt_deg, cfg.matrix_to_front_m,
                                    cfg.robot_half_width_m, cfg.matrix_flip, floor_file=floor_file)
                       if cfg.matrix_device else None)
        self.obstacle_off_for: object | None = None   # the human driver who turned the obstacle stop off
        self._ahead: tuple[tuple, dict] = ((), {})       # the last forward-gap answer, per sensor reading
        self.stall = StallWatch()                         # beamctl/stall.py: told to move, wheels not turning
        self._held_since: float | None = None            # forward held by the obstacle stop since (see _note_hold)
        self._held_logged = False

    @staticmethod
    def _range_sensors(spec: str) -> RangeSensors:
        try:
            return RangeSensors(spec)
        except ValueError as e:
            # Never none: a sensor quietly left out would drop out of the obstacle stop. Finding them all
            # automatically still checks what answers on each port.
            log.warning("--range-device %s; finding the distance sensors automatically", e)
            return RangeSensors("auto")

    # --- driver input ----------------------------------------------------------

    def set_target(self, linear: float, angular: float, owner: object, priority: int = PRIORITY_HUMAN) -> bool:
        """Returns False if another client currently holds control.

        A higher-priority client (a human) takes over immediately from a lower one (the brain);
        between equals, whoever is actively driving keeps control until their dead-man lapses.
        """
        if self.sleep.asleep:
            return False
        now = time.monotonic()
        d = self.drive
        active = d.owner is not None and d.owner is not owner and now - d.last_input < self.cfg.deadman_s
        if active and priority <= d.owner_priority:
            return False
        if not (math.isfinite(linear) and math.isfinite(angular)):
            linear = angular = 0.0
        d.owner = owner
        d.owner_priority = priority
        d.target_linear = _clamp(linear, self.cfg.max_linear)
        d.target_angular = _clamp(angular, self.cfg.max_angular)
        d.last_input = now
        if priority == PRIORITY_HUMAN:
            self._human_input(now)
        return True

    def _human_input(self, now: float) -> None:
        """A person touched a control: the AI's arm move, if any, stops at once (human override is absolute)."""
        self.drive.last_human_input = now
        if self.arm is not None and self.arm.moving and self.arm.by_kind == "brain":
            self.arm.hold("a person took over")

    def arm_command(self, m: dict, owner: object, priority: int = PRIORITY_HUMAN) -> tuple[bool, str]:
        """An arm order from a page: "arm_jog" {joint, dir} (held button), "arm_joint" {joint, deg}, "arm_stow",
        "arm_stop", "arm_let_go", "arm_hold".
        Whoever is driving has the arm too: refused while another driver is active."""
        arm = self.arm
        if arm is None:
            return False, "there's no arm"
        kind = m.get("type")
        d, now = self.drive, time.monotonic()
        if kind == "arm_stop":                         # anyone may freeze it, like STOP
            if priority == PRIORITY_HUMAN:
                d.last_human_input = now
            arm.hold("stopped from a page" if priority == PRIORITY_HUMAN else "the AI stopped it")
            return True, "arm stopped"
        if priority == PRIORITY_BRAIN and now - d.last_human_input < BRAIN_ARM_QUIET_S:
            return False, "a person is at the controls"
        if d.owner is not None and d.owner is not owner and now - d.last_input < self.cfg.deadman_s \
                and priority <= d.owner_priority:
            return False, "another driver has control"
        if priority == PRIORITY_HUMAN:
            self._human_input(now)
        if kind == "arm_gesture":
            return arm.gesture(str(m.get("name")), owner, "brain" if priority == PRIORITY_BRAIN else "human")
        if priority == PRIORITY_HUMAN and kind == "arm_record":
            return arm.record(bool(m.get("on")), owner)
        if priority == PRIORITY_HUMAN and kind == "arm_save":
            return arm.save_taught(str(m.get("name") or ""), owner)
        if priority == PRIORITY_HUMAN and kind == "arm_forget":
            return arm.forget_taught(str(m.get("name") or ""), owner)
        if kind == "arm_light":
            return arm.set_light(m.get("level"), owner)
        if kind == "arm_jog":
            return arm.jog(str(m.get("joint")), int(m.get("dir")), owner,
                           "brain" if priority == PRIORITY_BRAIN else "human")
        if kind == "arm_joint":
            return arm.move_joint(str(m.get("joint")), float(m.get("deg")), owner,
                                  "brain" if priority == PRIORITY_BRAIN else "human")
        if kind == "arm_stow":
            return arm.stow(owner, "brain" if priority == PRIORITY_BRAIN else "human")
        if kind == "arm_let_go":
            return arm.let_go(owner)
        if kind == "arm_hold":
            return arm.hold_again(owner)
        return False, "unknown arm order"

    def release(self, owner: object) -> None:
        if self.arm is not None:
            self.arm.left(owner)
        if self.drive.owner is owner:
            self.drive.owner = None
            self.drive.target_linear = self.drive.target_angular = 0.0
        if self.obstacle_off_for is owner:            # leaving turns the obstacle stop back on
            self.set_obstacle_stop(True, owner)
        if self.drive.estop_by is owner:              # the E-stop stays, but anyone may release it now
            self.drive.estop_by = None
        if self.drive.estop_driver is owner:
            self.drive.estop_driver = None

    def set_obstacle_stop(self, on: bool, owner: object) -> None:
        """A human driver may turn the obstacle stop off, for themselves only: it still holds for anyone else
        who drives (the AI included), and it's on again when they turn it back on or leave."""
        if on and self.obstacle_off_for is not None:
            self.obstacle_off_for = None
            log.info("obstacle stop back on")
        elif not on and self.obstacle_off_for is not owner:
            self.obstacle_off_for = owner
            log.warning("obstacle stop turned off by a driver")

    def standing_still(self) -> bool:
        d, link = self.drive, self.link
        return not (d.target_linear or d.target_angular
                    or abs(link.commanded_linear) > 0.005 or abs(link.commanded_angular) > 0.005)

    async def learn_matrix_floor(self, who: str) -> tuple[bool, str]:
        """The 8x8 sensor learns what each of its cells reads as floor (the robot still, the way ahead clear)."""
        if self.matrix is None:
            return False, "there's no 8x8 sensor"
        if self.sleep.asleep:
            return False, "the robot is asleep: wake it first"
        if not self.standing_still():
            return False, "stop the robot first: it has to stand still while the floor is learnt"
        ok, why = await self.matrix.learn_floor(self.standing_still)
        log.info("8x8 sensor floor %s (asked by %s): %s", "learnt" if ok else "not learnt", who, why)
        return ok, why

    def obstacle_stop_active(self) -> bool:
        if not self.cfg.obstacle_stop:
            return False
        return self.obstacle_off_for is None or self.drive.owner is not self.obstacle_off_for

    def ahead(self) -> dict:
        """The gap in front of the robot: {"gap_m": metres or None (nothing seen), "by": "lidar"/"sensor",
        "blind": a sensor is there but silent, or lost, "lost": a sensor seen since start (or named) is gone,
        "sensors": any at all, "max_forward": the speed it allows}."""
        rng, lid, mat = self.range, self.lidar, self.matrix
        rs = [r for s in (rng, mat) if s is not None for r in s.readings()]    # each distance sensor that's there
        lfresh = lid.fresh if lid is not None and lid.present else None     # None: no lidar
        lost = any(s is not None and s.lost for s in (rng, lid, mat))
        key = (tuple((r["fresh"], r["m"]) for r in rs), lfresh and lid.at, lost)
        if key == self._ahead[0]:
            return self._ahead[1]
        cfg, gaps = self.cfg, []
        # A corner sensor's reading counts in full, whichever way it faces: its beam is wide, and what it hears
        # may be in front of a wheel.
        gaps += [(r["m"], "sensor") for r in rs if r["fresh"] and r["m"] is not None]
        if lfresh:
            for a, d in lid.points:
                t = math.radians(a)
                x, y = d * math.cos(t), d * math.sin(t) + cfg.lidar_side_m   # from the robot's centre line
                if x > 0 and abs(y) <= cfg.robot_half_width_m:
                    gaps.append((x - cfg.lidar_to_front_m, "lidar"))
        gap, by = min(gaps) if gaps else (None, None)
        # A lost sensor counts as a silent one: what it saw (the low box, the glass) may still be there.
        blind = bool(any(not r["fresh"] for r in rs) or lfresh is False or lost)
        limit = cfg.max_linear
        if gap is not None:
            limit *= min(max((gap - cfg.obstacle_stop_m) / (cfg.obstacle_slow_m - cfg.obstacle_stop_m), 0.0), 1.0)
            if limit < OBSTACLE_MIN_SPEED:
                limit = 0.0                              # don't creep the last centimetres: stop
        if blind:
            limit = min(limit, cfg.obstacle_blind_speed)
        out = {"gap_m": None if gap is None else round(max(gap, 0.0), 2), "by": by, "blind": blind, "lost": lost,
               "sensors": bool(rs) or lfresh is not None or lost, "max_forward": round(limit, 3)}
        self._ahead = (key, out)
        return out

    def set_estop(self, on: bool, owner: object | None = None, who: str = "a driver") -> bool:
        """Anyone may engage it. Only the page that pressed it, or the one driving when it was pressed, may release
        it (anyone, once the pressing page has left), so a viewer can't undo someone else's stop: not even by
        sending a stop first to become the driver. who: for the log (a pilot id, no names).
        Returns False if the release was refused."""
        d = self.drive
        if on:
            if not d.estop:
                d.estop, d.estop_by, d.estop_driver = True, owner, d.owner
                log.warning("E-STOP engaged by %s", who)
            d.target_linear = d.target_angular = 0.0
            if self.arm is not None:
                self.arm.set_estop(True)             # the arm freezes too, and takes no orders until released
            return True
        if not d.estop:
            return True
        if not self.may_release_estop(owner):
            log.warning("E-stop release by %s refused: not the page that pressed it, nor the driver then", who)
            return False
        d.estop, d.estop_by, d.estop_driver = False, None, None
        if self.arm is not None:
            self.arm.set_estop(False)
        log.info("E-stop released by %s", who)
        return True

    def may_release_estop(self, owner: object | None) -> bool:
        d = self.drive
        return d.estop_by is None or owner is d.estop_by or (owner is not None and owner is d.estop_driver)

    def go_to_sleep(self, reason: str) -> None:
        self.drive.owner = None
        self.drive.target_linear = self.drive.target_angular = 0.0
        self.sleep.sleep(reason)

    def wake_up(self, reason: str) -> None:
        self.sleep.wake(reason)

    def _effective_target(self, now: float) -> tuple[float, float]:
        d = self.drive
        if d.estop or now - d.last_input > self.cfg.deadman_s:
            self.stall.limit(0.0, 0.0)                   # let go: a blocked way is free to try again
            self._note_hold(None, now)
            return 0.0, 0.0
        # Blocked wheels hold for every driver, even with the obstacle stop off: they're stuck on something.
        lin, ang = self.stall.limit(d.target_linear, d.target_angular)
        if self.arm is not None:
            arm = self.arm.drive_limit()
            if arm == "out":                              # the arm isn't stowed: no driving at all
                self._note_hold(None, now)
                return 0.0, 0.0
            if arm == "unknown":                          # starting up, lost, unplugged: slowly
                lin = _clamp(lin, self.cfg.obstacle_blind_speed)
                ang = _clamp(ang, self.cfg.arm_unknown_angular)
        if lin > 0 and self.obstacle_stop_active():
            a = self.ahead()
            lin = min(lin, a["max_forward"])            # forward only: backing away and turning stay free
            self._note_hold(a if lin <= 0 else None, now)
        else:
            self._note_hold(None, now)
        return lin, ang

    def _note_hold(self, a: dict | None, now: float) -> None:
        """Log forward being held by the obstacle stop (when it lasts a second: not every flicker), with what held
        it, and when it's free again: a stuck AI drive is otherwise a guess."""
        if a is None:
            if self._held_logged:
                log.info("forward free again after %.1f s", now - self._held_since)
            self._held_since, self._held_logged = None, False
            return
        if self._held_since is None:
            self._held_since = now
        if not self._held_logged and now - self._held_since >= 1.0:
            self._held_logged = True
            what = f"{a['by']} {a['gap_m']:.2f} m ahead" if a["gap_m"] is not None else "a silent or lost sensor"
            m = self.matrix.snapshot() if self.matrix is not None else None
            mat = f"; 8x8 {m.get('m')}" if m else ""
            r = self.range.snapshot() if self.range is not None else None
            log.info("forward held by %s%s%s", what, mat, f"; ultrasonic {r.get('m')}" if r else "")

    # --- serial callbacks ------------------------------------------------------

    def _on_data(self, data: bytes) -> None:
        for magic, pkt in self._reader.feed(data):
            if magic == p.STATUS_MAGIC:
                try:
                    self._replies.put_nowait(p.decode_status(pkt))
                except ValueError as e:
                    self.link.last_error = str(e)

    def _on_lost(self, exc: Exception) -> None:
        log.error("motor board link lost: %s", exc)
        self.link.connected = False
        self.link.last_error = str(exc)
        self.link.commanded_linear = self.link.commanded_angular = 0.0

    # --- main loop -------------------------------------------------------------

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="motor-loop")
        if self.arm is not None:
            self.arm.arm.start()
        for sensor in (self.range, self.lidar, self.matrix):
            if sensor is not None:
                sensor.start()

    def _arm_follow_sleep(self) -> None:
        """The arm follows the robot's sleep, however it came (a page, the night's schedule, a restart): parked
        (stowed, torque off) while asleep; torque on, where it is, once awake."""
        arm = self.arm
        if arm is None or (self._arm_parking is not None and not self._arm_parking.done()):
            return
        if self.sleep.asleep and not arm.asleep and arm.arm.state == "ready":
            self._arm_parking = asyncio.create_task(arm.park(), name="arm-park")
        elif not self.sleep.asleep and arm.asleep:
            arm.wake()

    async def stop(self) -> None:
        self._stopping = True
        if self._task:                     # first, so the loop can't slip a moving command between the zeros
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self.arm is not None:
            self.arm.hold("the server is stopping")
            await self.arm.arm.stop()
        for sensor in (self.range, self.lidar, self.matrix):
            if sensor is not None:
                await sensor.stop()
        powering_off = self.cfg.power_off_delay_s > 0 and await asyncio.to_thread(system_powering_off)
        if self._port.is_open:
            # Leave the board stopped. On a restart or reboot the pending power-cycle stays armed on purpose:
            # if nothing takes over, the robot reboots itself (Beam's own recovery behaviour).
            for _ in range(3):
                try:
                    self._port.write(p.velocity(0.0, 0.0, self._tag()))
                except OSError:
                    break
                await asyncio.sleep(self.cfg.command_interval_s)
            if powering_off:
                # Without this the armed power-cycle would start the robot again within 5 minutes.
                # The new order replaces the pending one (docs/motor-protocol.md, section 6).
                sent = 0
                for _ in range(3):
                    try:
                        self._port.write(p.power(self.cfg.power_off_delay_s, p.POWER_OFF))
                        sent += 1
                    except OSError:
                        pass
                    await asyncio.sleep(self.cfg.command_interval_s)
                if sent:
                    log.info("powering off: the base switches off in %d s", self.cfg.power_off_delay_s)
                    self.sleep.awake_next_start()
                else:
                    log.warning("powering off, but the base didn't take the off order: it may restart the robot")
            self._port.close()
        elif powering_off:
            log.warning("powering off with no link to the base: it may restart the robot within 5 minutes")

    async def _run(self) -> None:
        while not self._stopping:
            self._arm_follow_sleep()                   # here: it must work with the board unplugged too
            if not self._port.is_open:
                if not await self._open():
                    await asyncio.sleep(self.cfg.reopen_interval_s)
                    continue
            await self._cycle()

    async def _open(self) -> bool:
        try:
            self._port.open()
        except OSError as e:
            if self.link.last_error != str(e):
                log.warning("cannot open %s: %s", self.cfg.device, e)
            self.link.last_error = str(e)
            return False
        log.info("opened motor board at %s", self.cfg.device)
        self.link.reconnects += 1
        self.link.last_reply = time.monotonic()        # grace period before no-comm reset
        self._reader = p.PacketReader()
        self._drain_replies()
        self._send_watchdog()                          # first thing, always
        self._send(p.gyro_mode(self.cfg.gyro_mode))
        self._light_pending = True                     # a reconnected board may have reset its light
        return True

    async def _cycle(self) -> None:
        cfg, link = self.cfg, self.link
        t0 = time.monotonic()

        if t0 - link.watchdog_last_refresh >= cfg.watchdog_refresh_s:
            self._send_watchdog()

        dt = cfg.command_interval_s
        tgt_lin, tgt_ang = self._effective_target(t0)
        lin = _ramp(link.commanded_linear, tgt_lin, cfg.linear_accel * dt, cfg.linear_decel * dt)
        ang = _ramp(link.commanded_angular, tgt_ang, cfg.angular_accel * dt, cfg.angular_accel * dt)

        if self._light_pending and self._send(p.charging_color(cfg.light_color)):
            self._light_pending = False
        self._drain_replies()                          # Beam flushes input before every command
        if self._send(p.velocity(lin, ang, self._tag())):
            link.commanded_linear, link.commanded_angular = lin, ang
            try:
                status = await asyncio.wait_for(self._replies.get(), cfg.reply_timeout_s)
            except asyncio.TimeoutError:
                link.timeouts += 1
            else:
                link.status = status
                self.stall.update(time.monotonic(), status.encoder_l, status.encoder_r, lin, ang)
                link.replies += 1
                link.last_reply = time.monotonic()
                link.connected = True

        if self._port.is_open and time.monotonic() - link.last_reply > cfg.no_comm_reset_s:
            log.error("no reply from motor board for %.1f s; reopening port", cfg.no_comm_reset_s)
            link.connected = False
            # Never resume at speed after an outage.
            link.commanded_linear = link.commanded_angular = 0.0
            self.stall.reset()
            self._port.close()
            return

        elapsed = time.monotonic() - t0
        await asyncio.sleep(max(0.0, cfg.command_interval_s - elapsed))

    def _send(self, pkt: bytes) -> bool:
        try:
            self._port.write(pkt)
            return True
        except OSError as e:
            self.link.last_error = str(e)
            return False

    def _send_watchdog(self) -> None:
        if self._send(p.power(self.cfg.watchdog_delay_s, p.POWER_CYCLE)):
            self.link.watchdog_last_refresh = time.monotonic()

    def _drain_replies(self) -> None:
        while not self._replies.empty():
            self._replies.get_nowait()

    def _tag(self) -> int:
        mode = self.cfg.tag_mode
        if mode == "zero":
            return 0
        if mode == "counter":
            self._counter += 1
            return self._counter
        if mode == "board_time":
            return self.link.status.timestamp_us if self.link.status else 0
        # limiter: echo the board's limiter clock. The only tag the real board drives on (docs section 7).
        return self.link.status.limiter_tag if self.link.status else 0

    # --- telemetry -------------------------------------------------------------

    def snapshot(self) -> dict:
        now = time.monotonic()
        link, drive = self.link, self.drive
        return {
            "type": "status",
            "version": VERSION,
            "rocky_chords": self.cfg.rocky_chords,
            "link": {
                "connected": link.connected and now - link.last_reply < 0.5,
                "device": self.cfg.device,
                "replies": link.replies,
                "timeouts": link.timeouts,
                "reconnects": link.reconnects,
                "crc_errors": self._reader.crc_errors,
                "last_error": link.last_error,
                "watchdog_age_s": round(now - link.watchdog_last_refresh, 1) if link.watchdog_last_refresh else None,
            },
            "drive": {
                "estop": drive.estop,
                "deadman_active": now - drive.last_input > self.cfg.deadman_s,
                "driver": (None if drive.owner is None or now - drive.last_input > self.cfg.deadman_s
                           else "brain" if drive.owner_priority == PRIORITY_BRAIN else "human"),
                "commanded_linear": round(link.commanded_linear, 3),
                "commanded_angular": round(link.commanded_angular, 3),
                "max_linear": self.cfg.max_linear,
                "max_angular": self.cfg.max_angular,
                "obstacle": {"active": self.obstacle_stop_active(), "off": self.obstacle_off_for is not None,
                             **self.ahead()},
                "wheels": self.stall.snapshot(),
            },
            "board": link.status.to_dict() if link.status else None,
            "sleep": self.sleep.snapshot(),
            "range": self.range.snapshot() if self.range is not None else None,
            "lidar": self.lidar.snapshot() if self.lidar is not None else None,
            "matrix": self.matrix.snapshot() if self.matrix is not None else None,
            "arm": self.arm.snapshot() if self.arm is not None else None,
        }


def visitor_name(request: web.Request) -> str | None:
    """The driver's first name from Tailscale, e.g. "Alex", or None if unknown.

    `tailscale serve` adds Tailscale-User-Name for tailnet visitors. Trust it only on connections that
    arrive through that local proxy; a direct LAN client could send the header itself.
    """
    if request.remote not in ("127.0.0.1", "::1"):
        return None
    raw = request.headers.get("Tailscale-User-Name", "").strip()
    if not raw:
        return None
    if raw.startswith("=?"):                       # non-ASCII names arrive RFC 2047-encoded
        from email.header import decode_header, make_header
        try:
            raw = str(make_header(decode_header(raw)))
        except Exception:
            return None
    first = raw.split()[0] if raw.split() else ""
    first = "".join(ch for ch in first if ch.isalnum() or ch in "-'.")[:24]
    return first or None


def visitor_login(request: web.Request) -> str | None:
    """The driver's Tailscale login (unique, unlike the name), trusted only as visitor_name trusts its header."""
    if request.remote not in ("127.0.0.1", "::1"):
        return None
    return request.headers.get("Tailscale-User-Login", "").strip()[:120] or None


# The Beam+'s own two, and a Razer Kiyo Pro looking at the arm (its microphone is switched off by a udev rule).
CAMERA_ROLES = {"25a1:0006": "head", "25a1:0007": "nav", "1532:0e05": "arm"}


def _cameras(sysfs: str) -> list[tuple[str, str]]:
    """(device name, role) of each camera, in /dev/video* order."""
    cams = []
    for d in sorted(Path(sysfs).glob("video*"), key=lambda d: int(d.name[5:]) if d.name[5:].isdigit() else 0):
        try:
            if (d / "index").read_text().strip() != "0":      # each camera also has a metadata node
                continue
            usb = (d / "device").resolve().parent
            vid_pid = f"{(usb / 'idVendor').read_text().strip()}:{(usb / 'idProduct').read_text().strip()}"
        except OSError:
            vid_pid = ""
        cams.append((d.name, CAMERA_ROLES.get(vid_pid, "other")))
    return cams


def camera_roles(sysfs: str = "/sys/class/video4linux") -> list[str]:
    """The role of each camera, in /dev/video* order: the robot page's fallback guess at which is which.

    Both Beam+ cameras call themselves "M034-WDR" and Chromium shows no USB id, so the page can't tell
    them apart by label; which one becomes /dev/video0 depends on which firmware loaded first. Chromium
    doesn't always list them in that order, or only them, so the page asks cameras_in_use() instead.
    """
    return [role for _, role in _cameras(sysfs)]


VIDIOC_REQBUFS = 0xC0145608      # _IOWR('V', 8, struct v4l2_requestbuffers)


def cameras_in_use(sysfs: str = "/sys/class/video4linux", dev: str = "/dev") -> list[str]:
    """Roles of the cameras some program (the robot page) is capturing from right now. The page opens one
    camera at a time and asks, so it learns exactly which is which. A camera streams to one program at a
    time: asking it for zero buffers fails with EBUSY while another program has it, and changes nothing
    otherwise."""
    busy = []
    for name, role in _cameras(sysfs):
        try:
            fd = os.open(f"{dev}/{name}", os.O_RDWR | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            fcntl.ioctl(fd, VIDIOC_REQBUFS, bytearray(struct.pack("<IIII4x", 0, 1, 1, 0)))  # count, capture, mmap
        except OSError as e:
            if e.errno == errno.EBUSY:
                busy.append(role)
        finally:
            os.close(fd)
    return busy


def read_setup(path: str) -> dict | None:
    """Setup notes from the robot image (e.g. {"tailscale_login_url": ..., "url": ...}); None if absent."""
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def same_secret(given: str, secret: str) -> bool:
    """Constant-time comparison of a token or key. compare_digest raises TypeError on non-ASCII text (an error
    page instead of "unauthorized"), so compare the bytes; any text then simply matches or not."""
    return secrets.compare_digest(given.encode("utf-8", "surrogatepass"), secret.encode("utf-8", "surrogatepass"))


def _clamp(v: float, lim: float) -> float:
    return max(-lim, min(lim, v))


def _ramp(cur: float, tgt: float, up: float, down: float) -> float:
    """Move cur toward tgt; 'down' (toward zero / reversing) may be faster than 'up'."""
    if cur == tgt:
        return tgt
    slowing = abs(tgt) < abs(cur) or cur * tgt < 0
    step = down if slowing else up
    if cur < tgt:
        return min(tgt, cur + step)
    return max(tgt, cur - step)


# --- web -------------------------------------------------------------------------

def build_app(ctrl: MotorController, *, allow_remote_robot: bool = False,
              world_url: str | None = None) -> web.Application:
    """allow_remote_robot lets the robot media page connect from another machine (development only).

    world_url: the simulator's virtual-world endpoint (dev only); the robot test page then shows its camera.
    """
    cfg = ctrl.cfg
    # The phone's "Rocky listening" switch is remembered next to the sleep state.
    hub = MediaHub(cfg.brain_fps, os.path.join(os.path.dirname(cfg.sleep_state), "ears.json") if cfg.sleep_state else None,
                   asleep=lambda: ctrl.sleep.asleep)
    app = web.Application()

    def authorized(request: web.Request) -> bool:
        return cfg.token is None or same_secret(request.query.get("token", ""), cfg.token)

    def is_screen(request: web.Request) -> bool:
        """The robot's own screen or phone panel: on the robot itself, with this boot's screen key."""
        return is_local(request) and (cfg.screen_key is None
                                      or same_secret(request.query.get("screen_key", ""), cfg.screen_key))

    def is_local(request: web.Request) -> bool:
        # Behind `tailscale serve` (or any reverse proxy) every visitor arrives from 127.0.0.1,
        # so a forwarded request is never "the robot itself".
        proxied = any(h in request.headers for h in ("X-Forwarded-For", "Forwarded", "Tailscale-User-Login"))
        return request.remote in ("127.0.0.1", "::1") and not proxied

    robot_page_served: list[float] = []         # when the robot screen last loaded its page (kiosk watchdog)

    def page(name: str):
        async def handler(request: web.Request) -> web.StreamResponse:
            if not authorized(request):
                raise web.HTTPUnauthorized(text="Add ?token=... to the URL")
            if name == "robot.html":
                robot_page_served[:] = [time.monotonic()]
            return web.FileResponse(WEB_DIR / name, headers={"Cache-Control": "no-cache"})
        return handler

    async def status(request: web.Request) -> web.Response:
        if not authorized(request):
            raise web.HTTPUnauthorized()
        snap = ctrl.snapshot()
        snap["media"] = hub.snapshot()
        snap["setup"] = read_setup(cfg.setup_file)
        snap["cameras"] = camera_roles()
        snap["robot_page_age_s"] = round(time.monotonic() - robot_page_served[0], 1) if robot_page_served else None
        return web.json_response(snap)

    async def cameras_busy(request: web.Request) -> web.Response:
        if not authorized(request):
            raise web.HTTPUnauthorized()
        return web.json_response({"in_use": await asyncio.to_thread(cameras_in_use)})

    async def robot_ws(request: web.Request) -> web.WebSocketResponse:
        # The robot page owns the cameras and microphone, so only the robot itself may take that role.
        if not (is_screen(request) or allow_remote_robot):
            raise web.HTTPForbidden(text="the robot media page must run on the robot")
        if ctrl.sleep.asleep:
            # Asleep, the cameras and microphone stay closed: a page that started just as the robot fell asleep
            # must not connect anyway. It learns about waking from /api/status, and then reloads.
            raise web.HTTPServiceUnavailable(text="the robot is asleep")
        ws = web.WebSocketResponse(heartbeat=5.0)
        await ws.prepare(request)
        await hub.attach_robot(ws)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    await hub.audio_from_robot(msg.data)      # the microphone, only while listening is allowed
                    continue
                if msg.type != WSMsgType.TEXT:
                    continue
                if msg.data.startswith('{"type":"frame"'):
                    await hub.frame_from_robot(msg.data)      # fast path: relayed as-is, not parsed
                    continue
                try:
                    m = json.loads(msg.data)
                    if m.get("type") == "frame":              # same thing, differently formatted JSON
                        await hub.frame_from_robot(msg.data)
                    elif m.get("type") == "rtc":
                        await hub.from_robot(str(m["to"]), m["data"])
                    elif m.get("type") == "video_stats":
                        log.info("video to a driver: captured %s, sent %s", m.get("captured"), m.get("sent"))
                    elif m.get("type") == "volumes":
                        await hub.volumes_from_robot(m)
                    elif m.get("type") == "cameras":
                        log.info("robot page cameras: head=#%s nav=#%s, found by opening each: %s, roles %s, labels %s",
                                 m.get("head"), m.get("nav"), m.get("found"), m.get("roles"), m.get("all"))
                except (ValueError, TypeError, KeyError):
                    pass
        finally:
            await hub.detach_robot(ws)
        return ws

    async def panel_ws(request: web.Request) -> web.WebSocketResponse:
        # The phone on the robot (beam-setup phone forwards its localhost:8080 over USB): its camera is a
        # media source, so like the robot page it must be on the robot itself.
        if not (is_screen(request) or allow_remote_robot):
            raise web.HTTPForbidden(text="the panel must run on the phone attached to the robot")
        ws = web.WebSocketResponse(heartbeat=5.0)
        await ws.prepare(request)
        await hub.attach_panel(ws)

        async def push() -> None:
            while not ws.closed:
                snap = ctrl.snapshot()
                snap["media"] = hub.snapshot()
                try:
                    await ws.send_json(snap)
                except ConnectionError:
                    return
                await asyncio.sleep(0.5)
        pusher = asyncio.create_task(push())
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                if msg.data.startswith('{"type":"frame"'):
                    if not ctrl.sleep.asleep:                 # the rear camera, only while the brain asked
                        await hub.frame_from_panel(msg.data)
                    continue
                try:
                    m = json.loads(msg.data)
                    kind = m.get("type")
                    if kind == "sleep":
                        ctrl.go_to_sleep("someone at the robot")
                        await hub.sleep_changed()
                    elif kind == "wake":
                        ctrl.wake_up("someone at the robot")
                        await hub.sleep_changed()
                    elif kind == "frame":                     # same as above, differently formatted JSON
                        if not ctrl.sleep.asleep:
                            await hub.frame_from_panel(msg.data)
                    else:
                        await hub.from_panel(m)
                except (ValueError, TypeError, AttributeError):
                    pass
        finally:
            pusher.cancel()
            await hub.detach_panel(ws)
        return ws

    async def brain_ws(request: web.Request) -> web.WebSocketResponse:
        # The brain sees the cameras and may drive, so it needs its own key (not just the page token).
        if cfg.brain_key is None or not same_secret(request.query.get("key", ""), cfg.brain_key):
            raise web.HTTPForbidden(text="brain disabled or wrong key")
        ws = web.WebSocketResponse(heartbeat=5.0, max_msg_size=8 * 2**20)
        await ws.prepare(request)
        me = object()
        await hub.attach_brain(ws)
        log.info("brain connected from %s", request.remote)

        async def telemetry() -> None:
            # Heading, odometry and speeds for closed-loop moves ("turn 30 degrees", "drive 1 m").
            while not ws.closed:
                snap = ctrl.snapshot()
                snap["type"] = "telemetry"
                snap["you_are_driving"] = ctrl.drive.owner is me
                if ctrl.lidar is not None:                # finer than the driving page's, for the brain's map
                    snap["scan"] = ctrl.lidar.scan()
                try:
                    await ws.send_json(snap)
                except ConnectionError:
                    return
                await asyncio.sleep(0.1)
        pusher = asyncio.create_task(telemetry())
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    if m.get("type") == "drive":
                        # Lower priority than any human: denied while someone is driving.
                        ok = ctrl.set_target(float(m.get("linear", 0)), float(m.get("angular", 0)), me,
                                             priority=PRIORITY_BRAIN)
                        if not ok:
                            await ws.send_json({"type": "denied", "reason": "the robot is asleep" if ctrl.sleep.asleep
                                                else "a person is driving"})
                    elif m.get("type") == "stop":
                        ctrl.release(me)
                    elif m.get("type") in ("arm_gesture", "arm_stop"):
                        # Named gestures only (beamctl/arm.py GESTURES): the AI can't send the arm anywhere else.
                        ok, why = ctrl.arm_command(m, me, PRIORITY_BRAIN)
                        log.info("arm order %s from the brain: %s", m.get("type"), why)
                        await ws.send_json({"type": "arm_result", "ok": ok, "reason": why})
                    elif str(m.get("type", "")).startswith("arm_"):
                        await ws.send_json({"type": "denied", "reason": "the AI can only play arm gestures"})
                    else:
                        await hub.from_brain(m)
                except (ValueError, TypeError, AttributeError):
                    pass
        finally:
            pusher.cancel()
            ctrl.release(me)
            await hub.detach_brain(ws)
        return ws

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        if not authorized(request):
            raise web.HTTPUnauthorized()
        if request.query.get("role") == "robot":
            return await robot_ws(request)
        if request.query.get("role") == "brain":
            return await brain_ws(request)
        if request.query.get("role") == "panel":
            return await panel_ws(request)
        ws = web.WebSocketResponse(heartbeat=5.0)
        await ws.prepare(request)
        me = object()
        who = visitor_name(request)
        pid = await hub.attach_pilot(ws, who, visitor_login(request))
        await hub.greet_pilot(pid)
        peer = request.remote
        log.info("driver %sconnected from %s", f"{who} " if who else "", peer)

        async def push() -> None:
            while not ws.closed:
                snap = ctrl.snapshot()
                snap["media"] = hub.snapshot()
                snap["you_have_control"] = ctrl.drive.owner is me
                snap["obstacle_off_by_you"] = ctrl.obstacle_off_for is me
                snap["estop_by_you"] = ctrl.drive.estop and ctrl.drive.estop_by is me
                snap["can_release_estop"] = ctrl.drive.estop and ctrl.may_release_estop(me)
                try:
                    await ws.send_json(snap)
                except ConnectionError:
                    return
                await asyncio.sleep(1.0 / cfg.telemetry_hz)

        pusher = asyncio.create_task(push())
        learning: set[asyncio.Task] = set()       # floor learning for the 8x8 sensor, asked from this page
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    kind = m.get("type")
                    if kind == "drive":
                        ok = ctrl.set_target(float(m.get("linear", 0)), float(m.get("angular", 0)), me)
                        if not ok:
                            await ws.send_json({"type": "denied", "reason": "the robot is asleep" if ctrl.sleep.asleep
                                                else "another driver has control"})
                    elif kind == "stop":
                        ctrl.set_target(0.0, 0.0, me)
                    elif kind == "sleep":
                        ctrl.go_to_sleep(who or "a driver")
                        await hub.sleep_changed()
                    elif kind == "wake":
                        ctrl.wake_up(who or "a driver")
                        await hub.sleep_changed()
                    elif kind == "obstacle_stop":
                        ctrl.set_obstacle_stop(bool(m.get("on")), me)
                    elif kind == "matrix_floor":
                        if m.get("action") == "forget" and ctrl.matrix is not None:
                            ctrl.matrix.forget_floor()
                            log.info("8x8 sensor floor forgotten (asked by %s)", who or "a driver")
                            await ws.send_json({"type": "notice", "text": "8x8 sensor: floor forgotten"})
                        elif m.get("action") == "learn":
                            async def learn() -> None:          # in the background: STOP still gets through
                                ok, why = await ctrl.learn_matrix_floor(who or "a driver")
                                if not ws.closed:
                                    await ws.send_json({"type": "notice" if ok else "denied", "reason": why,
                                                        "text": f"8x8 sensor: {why}"})
                            learning.add(asyncio.create_task(learn()))
                            learning.difference_update({t for t in learning if t.done()})
                    elif kind in ("arm_jog", "arm_joint", "arm_stow", "arm_stop", "arm_let_go", "arm_hold", "arm_light",
                                  "arm_gesture", "arm_record", "arm_save", "arm_forget"):
                        ok, why = ctrl.arm_command(m, me)
                        if kind != "arm_jog" or not ok:          # a held button sends 5 a second: not each one
                            log.info("arm order %s from driving page %s: %s", kind, pid, why)
                            await ws.send_json({"type": "notice" if ok else "denied", "reason": why,
                                                "text": f"Arm: {why}"})
                    elif kind == "estop":
                        ctrl.set_estop(True, me, f"driving page {pid}")
                    elif kind == "release_estop":
                        if not ctrl.set_estop(False, me, f"driving page {pid}"):
                            await ws.send_json({"type": "denied", "reason": "only the page that pressed STOP, "
                                                "or the one driving, can release it"})
                    elif kind == "rtc":
                        await hub.from_pilot(pid, m["data"])
                    elif kind == "rear_light":
                        await hub.rear_light_from_pilot(bool(m.get("on")))
                    elif kind == "brain":
                        if m["data"].get("kind") == "chat" and ctrl.sleep.asleep:
                            await ws.send_json({"type": "notice", "text": "Rocky is asleep. Wake the robot first."})
                        else:
                            await hub.brain_cmd_from_pilot(pid, m["data"])
                except (ValueError, TypeError, AttributeError, KeyError):
                    await ws.send_json({"type": "error", "reason": "bad message"})
        finally:
            ctrl.release(me)
            pusher.cancel()
            await hub.detach_pilot(pid)
            log.info("driver %s disconnected", peer)
        return ws

    app.router.add_get("/", page("index.html"))
    app.router.add_get("/robot", page("robot.html"))
    app.router.add_get("/panel", page("panel.html"))

    async def face_script(request: web.Request) -> web.StreamResponse:
        # Rocky's face drawing (no data in it), so no token: the robot page loads it with a plain <script src>.
        return web.FileResponse(WEB_DIR / "rocky-face.js", headers={"Cache-Control": "no-cache",
                                                                     "Content-Type": "text/javascript"})
    app.router.add_get("/rocky-face.js", face_script)
    app.router.add_get("/api/status", status)
    app.router.add_get("/api/cameras-in-use", cameras_busy)
    app.router.add_get("/ws", ws_handler)

    if allow_remote_robot:
        # Development only: a face photo the robot page's test mode can show to its "camera".
        test_face = Path(__file__).resolve().parent.parent / "tests" / "data" / "face_a.jpg"

        async def face(request: web.Request) -> web.StreamResponse:
            if not test_face.exists():
                raise web.HTTPNotFound()
            return web.FileResponse(test_face)
        app.router.add_get("/test/face.jpg", face)

        if world_url:
            # Same-origin proxy so the robot test page can draw the virtual camera into a canvas.
            import aiohttp as _aiohttp

            def proxy(path: str):
                async def handler(request: web.Request) -> web.Response:
                    try:
                        async with _aiohttp.ClientSession() as s, s.get(world_url.rstrip("/") + path) as r:
                            body = await r.read()
                            return web.Response(body=body, content_type=r.content_type,
                                                headers={"Cache-Control": "no-store"})
                    except _aiohttp.ClientError:
                        raise web.HTTPServiceUnavailable(text="virtual world not running")
                return handler
            app.router.add_get("/test/camera.jpg", proxy("/camera.jpg"))
            app.router.add_get("/test/nav.jpg", proxy("/nav.jpg"))
            app.router.add_get("/test/map.png", proxy("/map.png"))
            app.router.add_get("/test/pose", proxy("/pose"))

    async def sleep_schedule() -> None:
        while True:
            # "Busy" = someone drove in the last minute: the night waits until they're done.
            ctrl.sleep.tick(datetime.now(), busy=time.monotonic() - ctrl.drive.last_input < 60)
            await hub.sleep_changed()
            await asyncio.sleep(10)

    tasks: list[asyncio.Task] = []

    async def on_startup(app: web.Application) -> None:
        ctrl.start()
        tasks.append(asyncio.create_task(sleep_schedule(), name="sleep-schedule"))

    async def on_cleanup(app: web.Application) -> None:
        for t in tasks:
            t.cancel()
        await ctrl.stop()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def main() -> None:
    ap = argparse.ArgumentParser(description="Beam+ motor server")
    ap.add_argument("--device", default=Config.device, help="motor board serial port (default %(default)s)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--max-linear", type=float, default=Config.max_linear, help="m/s (default %(default)s)")
    ap.add_argument("--max-angular", type=float, default=Config.max_angular, help="rad/s (default %(default)s)")
    ap.add_argument("--deadman", type=float, default=Config.deadman_s, help="seconds (default %(default)s)")
    ap.add_argument("--power-off-delay", type=int, default=Config.power_off_delay_s,
                    help="on poweroff, the base switches off this many seconds after the server stops "
                         "(default %(default)s; 0 = leave its 5-minute power-cycle armed)")
    ap.add_argument("--tag-mode", choices=["limiter", "board_time", "zero", "counter"], default=Config.tag_mode)
    # Secrets come from the environment ($BEAM_TOKEN, $BEAM_BRAIN_KEY): any program on the robot can read a
    # command line, but only this user and root can read its environment. The flags remain for development.
    ap.add_argument("--token", default=os.environ.get("BEAM_TOKEN") or None,
                    help="require ?token=... on the page URL (better: set $BEAM_TOKEN)")
    ap.add_argument("--setup-file", default=Config.setup_file, help=argparse.SUPPRESS)
    ap.add_argument("--tls-cert", help="serve HTTPS (needed for the pilot's microphone); see scripts/make-cert.sh")
    ap.add_argument("--tls-key")
    ap.add_argument("--brain-key", default=os.environ.get("BEAM_BRAIN_KEY") or None,
                    help="enable the brain connection (face recognition etc.) with this shared key "
                         "(better: set $BEAM_BRAIN_KEY)")
    ap.add_argument("--screen-key", default=os.environ.get("BEAM_SCREEN_KEY") or None,
                    help="per-boot key the robot screen and phone panel must show (better: set $BEAM_SCREEN_KEY)")
    ap.add_argument("--sleep-hours", help="sleep every night in this local-time window, e.g. 23:00-07:00")
    ap.add_argument("--backlight", default="auto",
                    help="screen backlight to switch off in sleep mode: a /sys/class/backlight/<name> path, "
                         "'auto' (default) or 'none'")
    ap.add_argument("--light-color", type=lambda s: int(s, 0), default=Config.light_color,
                    help="charging light colour, as the board understands it (default 0x0F00 = green; 0 = off)")
    ap.add_argument("--range-device", default="auto",
                    help="ultrasonic distance sensors: 'auto' (default: every CP2102 adapter sending their frames), 'none', "
                         "or ports, each with the way it faces: PORT@-30,PORT@0,PORT@30 (degrees, clockwise)")
    ap.add_argument("--lidar-device", default="auto",
                    help="2D lidar's serial port, 'auto' (default: a CP2102N adapter) or 'none'")
    ap.add_argument("--lidar-mask", default=Config.lidar_mask,
                    help="degrees (clockwise from straight ahead) the mast hides, e.g. 135-210; '' for none")
    ap.add_argument("--lidar-rotation", type=float, default=0.0,
                    help="degrees to add to the lidar's angles if its arrow doesn't point to the front")
    ap.add_argument("--matrix-device", default="auto",
                    help="8x8 matrix distance sensor's USB port, 'auto' (default: an RP2040 sending its frames) or 'none'")
    ap.add_argument("--matrix-height", type=float, default=Config.matrix_height_m,
                    help="its lens above the floor, metres (default %(default)s)")
    ap.add_argument("--matrix-tilt", type=float, default=Config.matrix_tilt_deg,
                    help="degrees it points down (negative: up; default %(default)s)")
    ap.add_argument("--matrix-to-front", type=float, default=Config.matrix_to_front_m,
                    help="how far behind the front edge it sits, metres (default %(default)s)")
    ap.add_argument("--matrix-flip", default="", choices=["", "x", "y", "xy"],
                    help="x: its left and right come out swapped; y: it's upside down")
    ap.add_argument("--arm-device", default=None,
                    help="the robot arm's serial port, by name (/dev/serial/by-id/...); default: no arm")
    ap.add_argument("--arm-speed", type=float, default=Config.arm_speed_deg,
                    help="arm moves, degrees a second (default %(default)s, at most 45)")
    ap.add_argument("--rocky-chords", action="store_true",
                    help="soft chords on the robot screen before Rocky speaks (default: off)")
    ap.add_argument("--no-obstacle-stop", action="store_true",
                    help="don't slow down and stop for obstacles ahead (lidar / ultrasonic sensor)")
    ap.add_argument("--obstacle-stop-m", type=float, default=Config.obstacle_stop_m,
                    help="stop driving forward at this gap in front, metres (default %(default)s)")
    ap.add_argument("--obstacle-slow-m", type=float, default=Config.obstacle_slow_m,
                    help="start slowing down at this gap in front, metres (default %(default)s)")
    ap.add_argument("--robot-half-width", type=float, default=Config.robot_half_width_m, help=argparse.SUPPRESS)
    ap.add_argument("--lidar-to-front", type=float, default=Config.lidar_to_front_m, help=argparse.SUPPRESS)
    ap.add_argument("--lidar-side", type=float, default=Config.lidar_side_m, help=argparse.SUPPRESS)
    # systemd's StateDirectory= sets $STATE_DIRECTORY: remember sleep there across restarts.
    ap.add_argument("--sleep-state", default=os.path.join(os.environ["STATE_DIRECTORY"], "sleep.json")
                    if os.environ.get("STATE_DIRECTORY") else None, help=argparse.SUPPRESS)
    ap.add_argument("--world-url", help=argparse.SUPPRESS)       # dev: simulator's virtual-world endpoint
    ap.add_argument("--allow-remote-robot", action="store_true",
                    help="development only: accept the robot media page from another machine")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    for name in ("BEAM_TOKEN", "BEAM_BRAIN_KEY", "BEAM_SCREEN_KEY"):     # read: don't hand them on to child programs
        os.environ.pop(name, None)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    cfg = Config(device=args.device, max_linear=min(args.max_linear, 1.0), max_angular=args.max_angular,
                 deadman_s=args.deadman, power_off_delay_s=max(0, args.power_off_delay),
                 tag_mode=args.tag_mode, token=args.token, setup_file=args.setup_file,
                 brain_key=args.brain_key, screen_key=args.screen_key, sleep_hours=args.sleep_hours,
                 backlight=None if args.backlight == "none" else args.backlight,
                 light_color=args.light_color, sleep_state=args.sleep_state,
                 range_device=None if args.range_device == "none" else args.range_device,
                 lidar_device=None if args.lidar_device == "none" else args.lidar_device,
                 lidar_mask=args.lidar_mask or None, lidar_rotation=args.lidar_rotation,
                 matrix_device=None if args.matrix_device == "none" else args.matrix_device,
                 matrix_height_m=args.matrix_height, matrix_tilt_deg=args.matrix_tilt, matrix_to_front_m=args.matrix_to_front,
                 matrix_flip=args.matrix_flip,
                 obstacle_stop=not args.no_obstacle_stop, obstacle_stop_m=args.obstacle_stop_m,
                 obstacle_slow_m=max(args.obstacle_slow_m, args.obstacle_stop_m + 0.05),
                 robot_half_width_m=args.robot_half_width, lidar_to_front_m=args.lidar_to_front,
                 lidar_side_m=args.lidar_side,
                 arm_device=None if args.arm_device in (None, "", "none") else args.arm_device,
                 arm_speed_deg=args.arm_speed,
                 rocky_chords=args.rocky_chords)
    if cfg.token is None:
        log.warning("no --token set: anyone on this network can drive the robot")
    ssl_ctx = None
    if args.tls_cert:
        import ssl
        ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ssl_ctx.load_cert_chain(args.tls_cert, args.tls_key)
    app = build_app(MotorController(cfg), allow_remote_robot=args.allow_remote_robot, world_url=args.world_url)
    # Access logs only with -v: the robot screen polls every few seconds and would flood the journal.
    web.run_app(app, host=args.host, port=args.port, ssl_context=ssl_ctx, print=None,
                access_log=logging.getLogger("aiohttp.access") if args.verbose else None)


if __name__ == "__main__":
    main()
