"""Rocky's small memory: facts kept only when asked, for the people who may control him, never logged, and the
driving page's list shown only to the household's drivers (and sent to that page alone)."""

import asyncio
import json
import logging
from datetime import date

import aiohttp

from beambrain.memory import MAX_FACT_CHARS, MAX_FACTS, Facts
from beambrain.rocky import MEMORY, NO_MEMORY, PERSONALITY, Rocky
from test_brain_relay import KEY, next_of, rig  # noqa: F401  (rig is a fixture)
from test_home import ScriptedLLM

DAY = date(2026, 11, 15)


def test_a_fact_survives_a_restart_and_forgetting_one_or_all(tmp_path):
    path = tmp_path / "rocky-facts.json"
    f = Facts(path)
    assert f.add("bins go out Thursday", DAY) == (True, "Kept: bins go out Thursday")
    assert f.add("  plant water on Sunday ", DAY)[0]
    assert f.add("Bins go out Thursday", DAY) == (True, "Already kept: Bins go out Thursday")
    again = Facts(path)
    assert [x["text"] for x in again.items] == ["bins go out Thursday", "plant water on Sunday"]
    assert again.items[0]["date"] == "2026-11-15" and set(again.items[0]) == {"text", "date"}  # no who, no audio
    assert again.forget(3)[0] is False
    assert again.forget(1) == (True, "Forgotten: bins go out Thursday")
    assert [x["text"] for x in Facts(path).items] == ["plant water on Sunday"]
    assert again.clear()[0] and Facts(path).items == []
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_the_cap_and_the_length_limit(tmp_path):
    f = Facts(tmp_path / "rocky-facts.json")
    assert f.add("x" * (MAX_FACT_CHARS + 1), DAY)[0] is False
    for i in range(MAX_FACTS):
        assert f.add(f"fact {i}", DAY)[0]
    ok, out = f.add("one more", DAY)
    assert not ok and "full" in out and len(f.items) == MAX_FACTS


async def test_asked_to_remember_he_keeps_it_and_the_note_carries_it(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    f = Facts(tmp_path / "rocky-facts.json")
    llm = ScriptedLLM({"name": "remember", "arguments": {"fact": "bins go out Thursday"}},
                      "[happy] Bins on Thursday. I remember.", "[neutral] Thursday.")
    rocky = Rocky(llm, memory=f)
    async with aiohttp.ClientSession() as s:
        _, _, actions = await rocky.reply(s, "remember that the bins go out on Thursday", spoken=True,
                                          may_control=True)
        assert actions == [{"tool": "remember", "ok": True}]
        assert MEMORY in llm.calls[0]["messages"][0]["content"]
        assert {"remember", "forget"} <= {t["function"]["name"] for t in llm.calls[0]["tools"]}
        await rocky.reply(s, "when do the bins go out?", spoken=True, may_control=True)
    assert "1. bins go out Thursday" in llm.calls[-1]["messages"][0]["content"]
    assert "bins" not in caplog.text and "Thursday" not in caplog.text          # never the words in the log


async def test_forget_by_number_or_all(tmp_path):
    f = Facts(tmp_path / "rocky-facts.json")
    f.add("bins go out Thursday", DAY)
    f.add("plant water on Sunday", DAY)
    llm = ScriptedLLM({"name": "forget", "arguments": {"which": "1"}}, "[neutral] Forgot bins.",
                      {"name": "forget", "arguments": {"which": "bins"}}, "[confused] Which one, question?",
                      {"name": "forget", "arguments": {"which": "all"}}, "[neutral] All gone.")
    rocky = Rocky(llm, memory=f)
    async with aiohttp.ClientSession() as s:
        assert (await rocky.reply(s, "forget about the bins", "Ann", may_control=True))[2] == \
            [{"tool": "forget", "ok": True}]
        assert [x["text"] for x in f.items] == ["plant water on Sunday"]
        assert (await rocky.reply(s, "forget bins", "Ann", may_control=True))[2] == [{"tool": "forget", "ok": False}]
        await rocky.reply(s, "forget everything", "Ann", may_control=True)
    assert f.items == []


async def test_someone_who_may_not_control_him_can_neither_add_nor_see(tmp_path):
    f = Facts(tmp_path / "rocky-facts.json")
    f.add("bins go out Thursday", DAY)
    llm = ScriptedLLM({"name": "remember", "arguments": {"fact": "door code 1234"}}, "[sad] Can't keep that.")
    async with aiohttp.ClientSession() as s:
        _, _, actions = await Rocky(llm, memory=f).reply(s, "remember the door code", "Visitor", may_control=False)
    first = llm.calls[0]
    assert not any(t["function"]["name"] in ("remember", "forget") for t in first.get("tools") or [])
    assert NO_MEMORY in first["messages"][0]["content"] and "bins" not in first["messages"][0]["content"]
    assert actions == [{"tool": "remember", "ok": False}] or actions == []   # a made-up call keeps nothing
    assert [x["text"] for x in f.items] == ["bins go out Thursday"]


def test_his_example_says_he_remembers():
    assert "I remember." in PERSONALITY


async def test_the_list_goes_only_to_the_household_driver_who_asked(rig, tmp_path):
    from beambrain.brain import Brain
    from beambrain.greeter import Greeter
    from beambrain.people import PeopleStore

    brain = Brain(None, PeopleStore(":memory-not-used:"), None, Greeter())
    brain.rocky = Rocky(ScriptedLLM("[happy] Hi."), memory=Facts(tmp_path / "rocky-facts.json"))
    brain.rocky.memory.add("bins go out Thursday", DAY)
    brain.rocky.memory.add("plant water on Sunday", DAY)
    brain.home_drivers = {"owner@example.com"}
    _, _, client = rig
    stop = asyncio.Event()
    runner = asyncio.create_task(brain.run(str(client.make_url("/ws")) + f"?role=brain&key={KEY}", stop))
    try:
        owner = await client.ws_connect("/ws", headers={"Tailscale-User-Name": "Owner",
                                                         "Tailscale-User-Login": "owner@example.com"})
        guest = await client.ws_connect("/ws", headers={"Tailscale-User-Name": "Guest",
                                                         "Tailscale-User-Login": "guest@example.com"})
        await next_of(owner, "brain")
        await owner.send_json({"type": "brain", "data": {"kind": "facts", "login": "guest@example.com"}})
        m = await next_of(owner, "rocky_facts")
        assert m["allowed"] and [f["text"] for f in m["facts"]] == ["bins go out Thursday", "plant water on Sunday"]
        assert "to" not in m
        await owner.send_json({"type": "brain", "data": {"kind": "facts_forget", "number": 1}})
        assert [f["text"] for f in (await next_of(owner, "rocky_facts"))["facts"]] == ["plant water on Sunday"]

        await guest.send_json({"type": "brain", "data": {"kind": "facts_clear", "login": "owner@example.com"}})
        m = await next_of(guest, "rocky_facts")
        assert m == {"type": "rocky_facts", "allowed": False, "facts": []}      # the login is the server's, not the page's
        assert [f["text"] for f in brain.rocky.memory.items] == ["plant water on Sunday"]
        try:
            stray = await next_of(guest, "rocky_facts", timeout=0.5)
        except asyncio.TimeoutError:
            stray = None
        assert stray is None                                                    # the owner's list never reached them
        for ws in (owner, guest):
            await ws.close()
    finally:
        stop.set()
        await runner
    assert json.loads((tmp_path / "rocky-facts.json").read_text())["facts"][0]["text"] == "plant water on Sunday"
