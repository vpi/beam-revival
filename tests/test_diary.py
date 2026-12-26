"""Rocky's trip diary: one line per AI trip, arm gesture and spell of a person driving him; today and yesterday
only; never who asked, drove or was where; in his notes only for the people who may send him places."""

import types
from datetime import datetime

import aiohttp

from beambrain.diary import MAX_LINES, Diary, trip_line
from beambrain.rocky import Rocky
from test_home import ScriptedLLM


def test_how_each_trip_ending_reads():
    assert trip_line("dock", "kitchen", "arrived", 5.62) == "dock to kitchen, arrived, 5.6 m"
    assert trip_line("kitchen", "dock", "docked: on the charger (3 tries)", 5.0) == "kitchen to dock, docked, 5.0 m"
    assert trip_line(None, "kitchen", "stopped: a person took over", 1.2) == "to kitchen, stopped by a person, 1.2 m"
    assert trip_line("dock", "tv", "stopped: E-STOP was pressed", 1.0) == "dock to tv, stopped by a person, 1.0 m"
    assert trip_line("dock", "tv", "stopped: lost connection to the robot", 1.0) == \
        "dock to tv, gave up (lost connection to the robot), 1.0 m"             # nobody stopped him
    assert "gave up" in trip_line("dock", "tv", "stopped: couldn't read the robot's telemetry", 1.0)
    assert "gave up" in trip_line("dock", "tv", "stopped: no camera frames", 1.0)
    assert trip_line("dock", "tv", "couldn't get there: no way through", 0.0) == "dock to tv, gave up (no way through)"
    assert trip_line("dock", "tv", "doesn't know where it is on the map", None) == \
        "dock to tv, gave up (doesn't know where it is on the map)"
    assert trip_line("dock", "tv", "couldn't get there: " + "x" * 50, 2.0) == "dock to tv, gave up, 2.0 m"


def test_midnight_rolls_today_into_yesterday_and_older_days_go(tmp_path):
    path = tmp_path / "rocky-diary.json"
    d = Diary(path)
    d.add(datetime(2026, 11, 13, 9, 0), "dock to kitchen, arrived, 5.6 m")
    d.add(datetime(2026, 11, 14, 9, 12), "dock to tv, arrived, 3.0 m")
    d.add(datetime(2026, 11, 15, 10, 5), "arm gesture: wave")
    again = Diary(path)
    assert [x["date"] for x in again.lines] == ["2026-11-14", "2026-11-15"]
    note = again.note(datetime(2026, 11, 15, 12, 0))
    assert note.startswith("What you did today (your own moves): 10:05 arm gesture: wave.") and "tv" not in note
    assert again.note(datetime(2026, 11, 16, 0, 1)) == ""                      # a new day: nothing yet
    for i in range(MAX_LINES + 5):
        again.add(datetime(2026, 11, 15, 11, 0), f"arm gesture: wave {i}")
    assert len(again.lines) == MAX_LINES
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def brain_with_diary(tmp_path):
    from beambrain.brain import Brain
    from beambrain.greeter import Greeter
    from beambrain.people import PeopleStore
    b = Brain(None, PeopleStore(":memory-not-used:"), None, Greeter())
    b.diary = Diary(tmp_path / "rocky-diary.json")
    b.local_now = lambda: datetime(2026, 11, 15, 14, 30)
    return b


def test_a_person_driving_is_one_line_with_the_metres_and_no_name(tmp_path, monkeypatch):
    b = brain_with_diary(tmp_path)
    clock = [1000.0]
    monkeypatch.setattr("beambrain.brain.time.monotonic", lambda: clock[0])
    odo = 0.0
    for step in range(30):                                   # 3 m in pieces, with a short pause in the middle
        clock[0] += 1
        odo += 0.1
        b._count_driven({"board": {"odometry_m": odo}})
        b._note_human_driving({"drive": {"driver": "human" if step != 15 else None},
                               "pilot": "Ann", "board": {"odometry_m": odo}})
    clock[0] += 61                                           # then nobody drives for a minute
    b._note_human_driving({"drive": {"driver": None}})
    assert [x["text"] for x in b.diary.lines] == ["a person drove you, 2.9 m"]
    assert "Ann" not in (tmp_path / "rocky-diary.json").read_text()


async def test_the_note_is_only_for_people_who_may_send_him_places(tmp_path):
    d = Diary(None)
    d.add(datetime(2026, 11, 15, 9, 12), "dock to kitchen, arrived, 5.6 m")
    trips = types.SimpleNamespace(names=lambda: ["dock", "kitchen"], go=None, ask=None, now=lambda: None,
                                  people=lambda: None, diary=lambda: d.note(datetime(2026, 11, 15, 12, 0)))
    llm = ScriptedLLM("[happy] Kitchen, this morning.", "[neutral] Not know.")
    async with aiohttp.ClientSession() as s:
        await Rocky(llm, trips=trips).reply(s, "where did you go today?", "Ann", may_control=True)
        await Rocky(llm, trips=trips).reply(s, "where did you go today?", "Visitor", may_control=False)
    assert "09:12 dock to kitchen, arrived, 5.6 m" in llm.calls[0]["messages"][0]["content"]
    assert "kitchen, arrived" not in llm.calls[1]["messages"][0]["content"]
