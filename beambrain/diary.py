"""Rocky's trip diary: what the robot itself did today and yesterday, so he can answer "where did you go today?".

One line per AI trip (from where to where, by the map's place names, how it ended and the metres), per arm gesture
he played, and per spell of a person driving him (the time and the metres only: a driver's route has no place
names). Never who asked, who drove or who was where: it is about the robot, not about people. Kept in the brain's
data folder (today and yesterday, 100 lines at most), never in a log."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

log = logging.getLogger("beambrain.diary")

MAX_LINES = 100
NOTE_LINES = 10
FAULTS = ("lost connection", "couldn't read", "no camera")     # a trip stopped by these wasn't stopped by a person


class Diary:
    def __init__(self, path: Path | None):
        self.path = path
        self.lines: list[dict] = []            # [{"date": "YYYY-MM-DD", "time": "HH:MM", "text"}], oldest first
        if path is not None and path.exists():
            try:
                saved = json.loads(path.read_text())
                self.lines = [{"date": str(x["date"]), "time": str(x["time"]), "text": str(x["text"])}
                              for x in saved.get("lines", []) if isinstance(x, dict)][-MAX_LINES:]
            except (OSError, ValueError, TypeError, KeyError) as e:
                log.warning("couldn't read the trip diary (%s); starting empty", type(e).__name__)

    def _keep(self, today: date) -> None:
        """Only today and yesterday, and at most MAX_LINES."""
        days = {today.isoformat(), (today - timedelta(days=1)).isoformat()}
        self.lines = [x for x in self.lines if x["date"] in days][-MAX_LINES:]

    def add(self, when: datetime, text: str) -> None:
        self.lines.append({"date": when.date().isoformat(), "time": when.strftime("%H:%M"), "text": text})
        self._keep(when.date())
        if self.path is None:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"lines": self.lines}, indent=1) + "\n")
            tmp.chmod(0o600)
            tmp.replace(self.path)
        except OSError as e:
            log.warning("couldn't save the trip diary: %s", type(e).__name__)

    def note(self, now: datetime) -> str:
        """Today's lines for his notes (the newest NOTE_LINES), or ""."""
        today = [x for x in self.lines if x["date"] == now.date().isoformat()][-NOTE_LINES:]
        if not today:
            return ""
        return ("What you did today (your own moves): " + "; ".join(f"{x['time']} {x['text']}" for x in today) +
                ". Don't recite them; answer when asked where you have been or what you did.")


def trip_line(start: str | None, to: str, result: str, metres: float | None) -> str:
    """"dock to kitchen, arrived, 5.6 m". result: run_move's ("arrived", "docked: on the charger…", "stopped: …",
    "couldn't get there: …", …)."""
    if result == "arrived":
        ended = "arrived"
    elif "docked: on the charger" in result:
        ended = "docked"
    elif result.startswith("stopped") and not any(f in result for f in FAULTS):
        ended = "stopped by a person"
    else:
        why = result.split(":", 1)[-1].strip() if ":" in result else result
        ended = f"gave up ({why})" if why and len(why) <= 40 else "gave up"
    where = f"{start} to {to}" if start and start != to else f"to {to}"
    dist = f", {metres:.1f} m" if metres is not None and metres >= 0.05 else ""
    return f"{where}, {ended}{dist}"
