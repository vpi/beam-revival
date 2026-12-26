"""Finding 9: the arm's supply voltage, from its own reading. No power refuses moves at once; low notes, too low
freezes and refuses (Stow too); high only notes; very high refuses gestures and jogs but not Stow; STOP and Let go
pass at every level; without an arm nothing changes."""

import asyncio
import math

import pytest

from beamctl import arm as armmod
from beamctl.arm import Supply
from beamctl.armsim import RADIO_MISSION
from test_armctl import STOW_MISSION, rig, until  # noqa: F401  (rig is a fixture)


def run(supply, volts, start, seconds, step=0.1):
    """Feed the same voltage for a while, 10 readings a second. Returns the state after."""
    t = start
    while t <= start + seconds + 1e-9:
        supply.feed(volts, t)
        t += step
    return supply.state


def test_each_threshold_holds_for_its_delay_first():
    s = Supply()
    assert run(s, 12.6, 0, 3) == "ok"
    assert run(s, 13.3, 4, 9) == "ok"                 # over 13.2 V, but not yet 10 s (the average lags too)
    assert run(s, 13.3, 13.1, 3) == "high"
    assert run(s, 14.2, 17, 1.0) == "high"            # very high needs 2 s
    assert run(s, 14.2, 18.1, 2.5) == "very high" and s.refusal() and s.refusal(stow=True) is None
    assert run(s, 13.9, 21, 3) == "very high"         # until under 13.8
    assert run(s, 13.5, 24.1, 3) == "high"
    s2 = Supply()
    assert run(s2, 9.8, 0, 1.5) == "ok" and run(s2, 9.8, 1.6, 1) == "low"
    assert s2.refusal() is None                       # low: only a note
    assert run(s2, 8.5, 3, 4.5) == "low" and s2.too_low and "too low" in s2.refusal(stow=True)


def test_high_doesnt_flicker_between_13_0_and_13_2():
    s = Supply()
    run(s, 13.3, 0, 12)
    assert s.state == "high"
    for i, v in enumerate([13.1, 13.05, 13.15, 13.1] * 10):    # in the gap: stays high
        s.feed(v, 12.1 + i * 0.1)
        assert s.state == "high"
    assert run(s, 12.8, 20, 3) == "ok"
    for i, v in enumerate([13.1, 13.15] * 30):                 # in the gap from below: stays ok
        s.feed(v, 24 + i * 0.1)
        assert s.state == "ok"


def test_no_power_is_at_once():
    s = Supply()
    run(s, 12.5, 0, 2)
    s.samples.clear()
    assert s.feed(0.4, 5) == "off" and "no power" in s.refusal(stow=True)


async def test_no_power_refuses_a_move_at_once_and_stop_and_let_go_still_work(rig):
    sim, c = await rig(mission=RADIO_MISSION)
    sim.volts = 0.3
    assert await until(lambda: c.arm.supply.state == "off", 5)
    ok, why = c.arm_command({"type": "arm_joint", "joint": "elbow", "deg": 150}, object())
    assert not ok and "no power" in why
    assert not c.arm_command({"type": "arm_stow"}, object())[0]
    assert c.arm_command({"type": "arm_stop"}, object())[0]
    assert c.arm_command({"type": "arm_let_go"}, object())[0]
    assert c.snapshot()["arm"]["supply"] == "off"
    sim.volts = 12.4
    assert await until(lambda: c.arm.supply.state == "ok", 5)
    assert c.arm_command({"type": "arm_hold"}, object())[0]


async def test_too_low_freezes_the_running_move(rig, monkeypatch):
    monkeypatch.setattr(armmod, "LOW_S", 0.3)
    sim, c = await rig(mission=RADIO_MISSION, move_scale=1)
    me = object()
    assert c.arm_command({"type": "arm_joint", "joint": "elbow", "deg": 150}, me)[0]
    await until(lambda: math.degrees(sim.pos["e"]) > 100, 5)
    sim.volts = 8.0
    assert await until(lambda: not c.arm.moving, 5)
    assert "too low" in (c.arm.why or "")
    ok, why = c.arm_command({"type": "arm_stow"}, me)
    assert not ok and "too low" in why
    assert c.arm_command({"type": "arm_let_go"}, me)[0]


async def test_high_never_refuses_and_very_high_refuses_a_gesture_but_not_stow(rig, monkeypatch):
    monkeypatch.setattr(armmod, "HIGH_S", 0.3)
    monkeypatch.setattr(armmod, "VERY_HIGH_S", 0.3)
    sim, c = await rig()
    assert await until(lambda: c.arm.state() == "stowed", 5)
    sim.volts = 13.5
    assert await until(lambda: c.arm.supply.state == "high", 5)
    ok, why = c.arm_command({"type": "arm_gesture", "name": "wave"}, object())
    assert ok, why
    assert await until(lambda: not c.arm.moving, 20)
    sim.volts = 14.3
    assert await until(lambda: c.arm.supply.state == "very high", 5)
    ok, why = c.arm_command({"type": "arm_gesture", "name": "wave"}, object())
    assert not ok and "too high" in why
    assert not c.arm_command({"type": "arm_jog", "joint": "elbow", "dir": -1}, object())[0]
    assert c.arm_command({"type": "arm_stow"}, object())[0]           # stowed already: fine either way
    assert c.snapshot()["arm"]["supply"] == "very high" and c.snapshot()["arm"]["supply_volts"] > 14


def test_without_an_arm_nothing_changes():
    from beamctl.server import Config, MotorController
    assert MotorController(Config(device="/dev/null")).snapshot()["arm"] is None
