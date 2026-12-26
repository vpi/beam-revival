"""Home numbers for Rocky: the air, the temperature inside and outside, and the plants, read from Home Assistant by
entity ID (home.py's values()), so nothing has to be exposed to Assist, renamed or moved in HA.

Which entities is a table on the brain only, `home-numbers.json` in its data folder: entity IDs can carry people's
names, so like the presence-sensor IDs they never go in the repo, its public copy, a log or a doc. Without the file
Rocky has no home_numbers tool. Its shape:

    {"air":     [{"says": "CO2", "entity": "sensor.x", "unit": "ppm", "band": "co2"}, ...],
     "inside":  [{"says": "living room", "entity": "sensor.y"}, ...],
     "outside": {"temperature": "sensor.z", "sky": "weather.w"},
     "plants":  [{"name": "plant one", "soil": "sensor.s", "watered": "input_datetime.d"}, ...],
     "bands":   {"co2": [[800, "fine"], [1200, "stuffy"], [null, "open a window"]], ...}}

A band is [upper limit (not included), word], the last one's limit null. What the tool returns names no entity."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

from .home import HomeError

log = logging.getLogger("beambrain.home_numbers")

TOPICS = ["air", "inside", "outside", "plants"]
NOT_ANSWERING = "sensor not answering"
DEFAULT_BANDS = {
    "co2": [[800, "fine"], [1200, "stuffy"], [None, "open a window"]],
    "pm2_5": [[12, "fine"], [35, "moderate"], [None, "poor"]],
    "tvoc": [[220, "fine"], [660, "moderate"], [None, "high"]],
}


def load(path: Path) -> HomeNumbers | None:
    """The table, or None (no file, or not understood: then no tool, and a warning that names no entity)."""
    try:
        cfg = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("home numbers file not understood (%s): no home_numbers tool", type(e).__name__)
        return None
    return HomeNumbers(cfg) if isinstance(cfg, dict) else None


def _number(value: tuple[str, str | None] | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value[0])
    except ValueError:
        return None                       # "unavailable", "unknown", ...


def _fmt(x: float, decimals: int) -> str:
    return f"{x:.{decimals}f}" if decimals else f"{round(x)}"


def _days(value: tuple[str, str | None] | None, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(value[0][:10])).days if value else None
    except ValueError:
        return None


def _ago(days: int) -> str:
    return "watered today" if days <= 0 else "watered yesterday" if days == 1 else f"watered {days} days ago"


class HomeNumbers:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.bands = {**DEFAULT_BANDS, **(cfg.get("bands") or {})}

    def _ids(self, topic: str) -> list[str]:
        c = self.cfg.get(topic)
        if topic == "outside":
            return [v for v in (c or {}).values() if isinstance(v, str)]
        if topic == "plants":
            return [p[k] for p in c or [] for k in ("soil", "watered") if isinstance(p.get(k), str)]
        return [x["entity"] for x in c or [] if isinstance(x.get("entity"), str)]

    def verdict(self, band: str | None, x: float) -> str:
        for limit, word in self.bands.get(band) or []:
            if limit is None or x < limit:
                return word
        return ""

    async def report(self, session, home, topic: str, today: date) -> tuple[bool, str]:
        """(worked, one plain line for him to put in his own words). Never a made-up number: a sensor that doesn't
        answer says so."""
        if topic not in TOPICS or not self.cfg.get(topic):
            return False, f"No home numbers for {topic!r}. Topics: {', '.join(t for t in TOPICS if self.cfg.get(t))}."
        try:
            v = await home.values(session, self._ids(topic))
        except Exception as e:                    # HomeError, or HA not reachable at all
            log.warning("home numbers: Home Assistant didn't answer (%s)", type(e).__name__ if not isinstance(e, HomeError) else e)
            return False, "Home Assistant didn't answer."
        c = self.cfg[topic]
        if topic == "air":
            parts = []
            for x in c:
                n = _number(v.get(x["entity"]))
                if n is None:
                    parts.append(f"{x['says']}: {NOT_ANSWERING}")
                    continue
                word = self.verdict(x.get("band"), n)
                parts.append(f"{x['says']} {_fmt(n, 0)} {x.get('unit') or (v[x['entity']][1] or '')}".rstrip()
                             + (f" ({word})" if word else ""))
            line = "air: " + "; ".join(parts)
        elif topic == "inside":
            parts = []
            for x in c:
                n = _number(v.get(x["entity"]))
                parts.append(f"{x['says']}: {NOT_ANSWERING}" if n is None else f"{x['says']} {_fmt(n, 1)} °C")
            line = "inside: " + "; ".join(parts)
        elif topic == "outside":
            n = _number(v.get(c.get("temperature", "")))
            sky = v.get(c.get("sky", ""))
            sky = None if sky is None or sky[0] in ("unavailable", "unknown") else \
                sky[0].replace("partlycloudy", "partly cloudy").replace("clear-night", "clear").replace("-", " ")
            if n is None and sky is None:
                line = f"outside: {NOT_ANSWERING}"
            else:
                line = ("outside: " + ", ".join(p for p in (None if n is None else f"{_fmt(n, 1)} °C", sky) if p) +
                        " (the weather service's reading for the city, not a sensor at the home)")
        else:
            parts = []
            for p in c:
                soil, days = _number(v.get(p.get("soil", ""))), _days(v.get(p.get("watered", "")), today)
                bits = [f"soil {NOT_ANSWERING}" if soil is None else f"soil {_fmt(soil, 0)} %"]
                if days is not None:
                    bits.append(_ago(days))
                parts.append(f"{p.get('name', 'a plant')} " + ", ".join(bits))
            line = "plants: " + "; ".join(parts)
        log.info("home numbers: %s", topic)            # the topic only: never an entity ID
        return True, line
