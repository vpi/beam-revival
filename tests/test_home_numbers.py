"""Section 7 of the Rocky draft: the air, the temperature inside and outside, and the plants, read from Home
Assistant by entity ID. A sensor that doesn't answer says so (never a number); no file or no may_control, no tool;
entity IDs never reach what he's told or the log. The IDs here are made up."""

import json
import logging
from datetime import date

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from beambrain.home import HomeAssistant
from beambrain.home_numbers import HomeNumbers, load
from beambrain.rocky import HOME_NUMBERS_PROMPT, Rocky
from test_home import ScriptedLLM

TABLE = {
    "air": [{"says": "CO2", "entity": "sensor.air_co2", "unit": "ppm", "band": "co2"},
            {"says": "fine dust", "entity": "sensor.air_pm", "unit": "µg/m³", "band": "pm2_5"},
            {"says": "TVOC", "entity": "sensor.air_tvoc", "unit": "ppb", "band": "tvoc"}],
    "inside": [{"says": "living room", "entity": "sensor.t_living"},
               {"says": "kitchen", "entity": "sensor.t_kitchen"},
               {"says": "bedroom", "entity": "sensor.t_bed"}],
    "outside": {"temperature": "sensor.city_temperature", "sky": "weather.city"},
    "plants": [{"name": "plant one", "soil": "sensor.soil_1", "watered": "input_datetime.watered_1"},
               {"name": "plant two", "soil": "sensor.soil_2", "watered": "input_datetime.watered_2"}],
}
STATES = {"sensor.air_co2": "500", "sensor.air_pm": "18", "sensor.air_tvoc": "68.4",
          "sensor.t_living": "23.14", "sensor.t_kitchen": "unavailable", "sensor.t_bed": "unknown",
          "sensor.city_temperature": "9.6", "weather.city": "partlycloudy",
          "sensor.soil_1": "35.85", "input_datetime.watered_1": "2026-11-09",
          "sensor.soil_2": "39.63", "input_datetime.watered_2": "2026-11-11 08:30:00"}
TODAY = date(2026, 11, 15)


@pytest.fixture
async def ha():
    states = dict(STATES)
    seen = {"down": False}

    async def get(request):
        if seen["down"]:
            return web.Response(status=502)
        eid = request.match_info["eid"]
        if eid not in states:
            return web.json_response({"message": "Entity not found."}, status=404)
        return web.json_response({"entity_id": eid, "state": states[eid], "attributes": {}})
    app = web.Application()
    app.router.add_get("/api/states/{eid}", get)
    server = TestServer(app)
    await server.start_server()
    yield HomeAssistant(str(server.make_url("/api/mcp")), "secret-token"), states, seen
    await server.close()


async def test_every_topic_reads_plainly_and_a_silent_sensor_says_so(ha, caplog):
    caplog.set_level(logging.INFO)
    home, states, seen = ha
    n = HomeNumbers(TABLE)
    async with aiohttp.ClientSession() as s:
        assert await n.report(s, home, "air", TODAY) == (
            True, "air: CO2 500 ppm (fine); fine dust 18 µg/m³ (moderate); TVOC 68 ppb (fine)")
        assert await n.report(s, home, "inside", TODAY) == (
            True, "inside: living room 23.1 °C; kitchen: sensor not answering; bedroom: sensor not answering")
        assert await n.report(s, home, "outside", TODAY) == (
            True, "outside: 9.6 °C, partly cloudy (the weather service's reading for the city, not a sensor at "
                  "the home)")
        assert await n.report(s, home, "plants", TODAY) == (
            True, "plants: plant one soil 36 %, watered 6 days ago; plant two soil 40 %, watered 4 days ago")
        del states["sensor.air_pm"]                                       # 404: renamed or removed in HA
        assert "fine dust: sensor not answering" in (await n.report(s, home, "air", TODAY))[1]
        seen["down"] = True
        assert await n.report(s, home, "inside", TODAY) == (False, "Home Assistant didn't answer.")
    ours = " | ".join(r.getMessage() for r in caplog.records if r.name.startswith("beambrain"))
    assert "home numbers: air" in ours
    for eid in STATES:
        assert eid not in ours


async def test_days_since_watering_across_midnight_and_a_month_end(ha):
    home, states, _ = ha
    n = HomeNumbers({"plants": [TABLE["plants"][0]]})
    states["input_datetime.watered_1"] = "2026-11-30"
    async with aiohttp.ClientSession() as s:
        assert "watered today" in (await n.report(s, home, "plants", date(2026, 11, 30)))[1]
        assert "watered yesterday" in (await n.report(s, home, "plants", date(2026, 12, 1)))[1]
        assert "watered 3 days ago" in (await n.report(s, home, "plants", date(2026, 12, 3)))[1]
        states["input_datetime.watered_1"] = "unknown"
        line = (await n.report(s, home, "plants", TODAY))[1]
        assert line == "plants: plant one soil 36 %"                     # no date: no guess


def test_the_bands_edges():
    n = HomeNumbers({})
    assert [n.verdict("co2", x) for x in (799, 800, 1199, 1200)] == ["fine", "stuffy", "stuffy", "open a window"]
    assert [n.verdict("pm2_5", x) for x in (11.9, 12, 35)] == ["fine", "moderate", "poor"]
    assert [n.verdict("tvoc", x) for x in (219, 220, 660)] == ["fine", "moderate", "high"]
    tuned = HomeNumbers({"bands": {"co2": [[1000, "fine"], [None, "stuffy"]]}})
    assert tuned.verdict("co2", 900) == "fine"


def test_no_file_no_tool(tmp_path):
    assert load(tmp_path / "home-numbers.json") is None
    (tmp_path / "home-numbers.json").write_text("not json")
    assert load(tmp_path / "home-numbers.json") is None
    (tmp_path / "home-numbers.json").write_text(json.dumps(TABLE))
    assert load(tmp_path / "home-numbers.json").cfg == TABLE


async def test_rocky_uses_it_only_for_people_who_get_the_home_tools(ha):
    home, _, _ = ha
    home.tools = lambda s: _no_tools()
    llm = ScriptedLLM({"name": "home_numbers", "arguments": {"topic": "inside"}}, "[thinking] Living room 23.",
                      "[neutral] Hello.")
    rocky = Rocky(llm, home=home, numbers=HomeNumbers(TABLE))
    async with aiohttp.ClientSession() as s:
        _, _, actions = await rocky.reply(s, "how warm is it inside?", spoken=True, may_control=True)
        assert actions == [{"tool": "home_numbers", "args": {"topic": "inside"}, "ok": True}]
        told = [m["content"] for m in llm.calls[1]["messages"] if m["role"] == "tool"]
        assert told == ["inside: living room 23.1 °C; kitchen: sensor not answering; bedroom: sensor not answering"]
        assert HOME_NUMBERS_PROMPT.strip() in llm.calls[0]["messages"][0]["content"]
        await rocky.reply(s, "how warm is it inside?", "Visitor", may_control=False)
    last = llm.calls[-1]
    assert not any(t["function"]["name"] == "home_numbers" for t in last.get("tools") or [])
    assert HOME_NUMBERS_PROMPT.strip() not in last["messages"][0]["content"]
    for call in llm.calls:
        assert "sensor.t_living" not in json.dumps(call["messages"])


async def _no_tools():
    return []


async def test_ha_slow_to_list_its_tools_isnt_told_as_not_for_you(ha):
    # 2026-11-16: HA timed out listing its tools; told "you have NO home tools ... not for this person", he
    # refused to read the air too. For someone allowed it's "not answering right now", and home_numbers stays.
    from beambrain.home import HomeError
    from beambrain.rocky import HOME_DOWN_PROMPT, NO_HOME_PROMPT
    home, _, _ = ha

    async def slow(s):
        raise HomeError("not answering (will try again shortly)")
    home.tools = slow
    llm = ScriptedLLM("[neutral] Air fine.", "[neutral] Hello.")
    rocky = Rocky(llm, home=home, numbers=HomeNumbers(TABLE))
    async with aiohttp.ClientSession() as s:
        await rocky.reply(s, "how is the air?", spoken=True, may_control=True)
        await rocky.reply(s, "turn on the light", "Visitor", may_control=False)
    allowed, other = (" ".join(m["content"] for m in c["messages"] if m["role"] == "system") for c in llm.calls)
    assert HOME_DOWN_PROMPT.strip() in allowed and NO_HOME_PROMPT.strip() not in allowed
    assert any(t["function"]["name"] == "home_numbers" for t in llm.calls[0]["tools"])
    assert NO_HOME_PROMPT.strip() in other and HOME_DOWN_PROMPT.strip() not in other
