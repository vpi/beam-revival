"""Rocky's small memory: short facts he was asked to keep ("remember that the bins go out Thursday").

Only on request (his remember tool, which he may use only when someone asks), in his own short words, with the
date: not who said it, not the sentence as spoken, no audio. One JSON file in the brain's data folder, never in a
log and never in the repo or its public copy. Facts go into his notes for the people who may control him, and
the household's drivers can read and delete them from the driving page."""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

log = logging.getLogger("beambrain.memory")

MAX_FACTS = 50
MAX_FACT_CHARS = 120


class Facts:
    def __init__(self, path: Path | None):
        self.path = path
        self.items: list[dict] = []          # [{"text", "date": "YYYY-MM-DD"}], oldest first
        if path is not None and path.exists():
            try:
                saved = json.loads(path.read_text())
                self.items = [{"text": str(f["text"])[:MAX_FACT_CHARS], "date": str(f.get("date", ""))}
                              for f in saved.get("facts", []) if isinstance(f, dict) and f.get("text")][:MAX_FACTS]
            except (OSError, ValueError, TypeError, KeyError) as e:
                log.warning("couldn't read Rocky's remembered facts (%s); starting empty", type(e).__name__)

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"facts": self.items}, indent=1) + "\n")
            tmp.chmod(0o600)
            tmp.replace(self.path)
        except OSError as e:
            log.warning("couldn't save Rocky's remembered facts: %s", type(e).__name__)

    def add(self, text: str, today: date) -> tuple[bool, str]:
        """-> (kept, what to tell him). The words are never logged."""
        text = " ".join(str(text or "").split())
        if not text:
            return False, "Not kept: nothing to remember."
        if len(text) > MAX_FACT_CHARS:
            return False, f"Not kept: too long. Say it in at most {MAX_FACT_CHARS} characters."
        if len(self.items) >= MAX_FACTS:
            return False, f"Not kept: your memory is full ({MAX_FACTS} facts). Something must be forgotten first."
        if any(f["text"].lower() == text.lower() for f in self.items):
            return True, f"Already kept: {text}"
        self.items.append({"text": text, "date": today.isoformat()})
        self._save()
        log.info("Rocky kept a fact (%d now)", len(self.items))
        return True, f"Kept: {text}"

    def forget(self, number: int) -> tuple[bool, str]:
        """number: 1-based, as in his notes and on the driving page."""
        if not 1 <= number <= len(self.items):
            return False, f"Not done: no fact number {number}."
        gone = self.items.pop(number - 1)
        self._save()
        log.info("Rocky forgot a fact (%d left)", len(self.items))
        return True, f"Forgotten: {gone['text']}"

    def clear(self) -> tuple[bool, str]:
        n = len(self.items)
        self.items = []
        self._save()
        log.info("Rocky forgot all his facts (%d)", n)
        return True, f"Forgotten: all {n} facts."

    def note(self) -> str:
        """For his background note; "" when there's nothing."""
        if not self.items:
            return ""
        listed = "; ".join(f"{i}. {f['text']} ({f['date']})" for i, f in enumerate(self.items, 1))
        return ("Things you were asked to remember (number, fact, date kept): " + listed +
                ". Use them when they help; don't recite them.")
