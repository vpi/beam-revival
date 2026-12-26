# Rocky: a personality for the robot (experimental)

Rocky is the Eridian engineer from *Project Hail Mary*, living in the Beam+. He has an animated face on the
robot screen and answers out loud, in short in-character sentences. The idea and much of the code come from
[desk-robot](https://github.com/cgro00/desk-robot) (MIT), a small desk robot with the same character.

He's built one or two features at a time, each tried on the lab stick before the next:

| Step | What | State |
|---|---|---|
| 1 | Face, personality and voice (Piper, or the Fish Audio Rocky clone); you **type** to him from the driving page | **done** |
| 2 | He **listens** through the robot's microphone ("hey Rocky"), only while awake and nobody drives, with a sign on screen | **done** |
| + | He switches **Home Assistant** lights and devices when asked ("turn on the stove lamp") | **done** |
| + | He knows **who is where** from Home Assistant presence sensors in rooms that are places ("where is everyone?", "come find me") | **new, to try** |
| 3 | He **sees** when asked: "what do you see?", "is the floor clear?" (head and floor cameras) | **done** |
| 3b | "What's behind you?" (the phone's rear camera), and looking without being asked | later |
| 4 | Polish: a **wave** wakes him, a **faster voice** (streamed; other Fish models and settings compared, the current one kept), a **personality editor** | **done** |

## Step 1: typed chat

Needs the brain ([brain.md](brain.md)) with an AI key (`~/beam-brain/ai.key`). When the brain is connected,
the driving page has a **🤖 Talk to Rocky (AI)** card. Type a message and press Enter:

1. The robot screen's eyes turn purple and show **thinking** while the AI answers (about 3 seconds).
2. Rocky's reply is spoken in the room (the Piper voice) and shown in a purple bubble labelled
   **"🤖 Rocky (AI)"**, while his face shows the reply's emotion and his mouth moves with his voice.
3. Every driver's Rocky card shows the exchange.

He knows who typed (the driver's Tailscale name) and the names of people the face recognition sees, and
remembers the last 8 exchanges (forgotten after 10 quiet minutes). He looks through his cameras only
when a question needs it (step 3).

**The face** is desk-robot's: two eyes on a 128×64 grid with twelve emotions (neutral, happy, sad, angry,
surprised, sleepy, thinking, curious, skeptical, excited, love, confused), blinks, glances and small
flourishes like tears, hearts or a "?". It replaces the robot screen's old round eyes, in the same colours:
white when idle, green with a driver connected, and **purple whenever the AI speaks or drives**, so the room
can always tell AI from a person. It's on the robot screen only, not on the phone panel.

**Privacy:** what you type, the recent conversation, your first name and the names of people in view go to
the AI service (Synthetic). So does a short note about his body: the time and weekday (the home's,
from the brain's `--timezone` or `$BEAM_TZ`), the battery voltage and whether he's charging, and the metres
driven today (counted from the wheels by the brain, from midnight; a brain restart starts it again).
Conversations aren't stored. Two small files stay on the brain: the facts someone asked him to remember, and a
diary of his own moves (today and yesterday); both are described below. The Piper voice is made on the brain host.

### Voice: Piper or Fish Audio

Piper (local, free) is the default. Optionally, Rocky can speak with a **Fish Audio** voice: by default the
community-made Rocky clone that desk-robot uses (a fan upload for personal use; it may disappear one day).

1. Create an API key at [fish.audio](https://fish.audio) and add **API credit** on its developers page (API
   credit is separate from app credit). Prices per desk-robot's README, October 2026: about $2.25 per
   1,000 replies with Fish's standard model.
2. Put the key in `~/beam-brain/fish.key` on the brain host (`chmod 600`) and restart `beam-brain`.
3. The Rocky card gets a **Voice** switch (shared by every driver, and remembered across restarts in `~/beam-brain/data/rocky.json`). Greetings use the same voice. Each reply in the card shows which voice
   spoke and how long until its sound started. The Fish voice is **streamed**: the robot plays it as Fish
   makes it, so he starts talking about 0.3 s after his reply is ready (instead of ~1.3 s for the whole clip).

If Fish fails (no credit, no internet), Rocky speaks with Piper instead and the driving page says why. With
the Fish voice, Rocky's reply text also goes to Fish Audio. Other voices: `--fish-voice <id>` (the id from a
voice's page on fish.audio) and `--fish-model` in `BEAM_BRAIN_ARGS`.

**Chords:** with `ROCKY_CHORDS=yes` in the robot's `beam.conf` (off by default), the robot screen plays two soft
chords, about half a second, as each reply (and each greeting) starts: brighter when he's happy, lower when sad,
rising for a question. They're made in the page (no sound files, nothing fetched), follow his volume, and never
hold up his words: the voice comes in over them as soon as it's ready. Not while asleep or while a person drives.
His microphone treats them as his own voice, so they can't wake him or be heard as words.

**Asleep:** no Rocky. The driving page says so, and the robot's screen, cameras and microphone stay off.

## Step 2: talking to him in the room

When **nobody is driving**, say **"hey Rocky"** and talk normally; he answers out loud. For a minute after
each exchange you don't need his name. "Hey Rocky" alone gets a "Question?" (after a short wait, in case
you go on).

- **Say it first:** "hey Rocky" (or "hi" / "okay Rocky", after an "um" or "oh" if you like) wakes him only at
  the start of what you say, or of a sentence. "We had a rocky start" or "hi Ricky" in the middle of room
  talk doesn't; "Rocky?" on its own does.

- **When he listens:** only while the robot is awake, the brain is connected, and **no driver is connected**
  (a driver's conversation is theirs; drivers type to him instead). The server enforces it: the moment a
  driver connects, the microphone stops going to the brain. Asleep, nothing is captured at all.
- **Shown in the room:** "👂 Rocky is listening · say "hey Rocky"" in the robot screen's corner whenever
  the microphone goes to the brain, and "👂 Rocky is listening to you" (highlighted) after his name.
- **Switch it off:** the robot's phone has a **👂 Rocky is listening · tap to stop** button. Off, the robot
  screen shows "🔇 Rocky's microphone is off" and nothing goes to the brain until someone taps it on again;
  the switch is remembered across restarts. (Typed chat from drivers still works.)
- **Pauses mid-sentence:** if you go on talking while he's still thinking (his face shows it), he drops his
  half-made answer and answers your whole sentence. Once he has started speaking it's too late; say it again.
- **Who's talking:** if the face recognition sees exactly one person it knows, he takes it that they spoke.
- **On the brain host, nothing to the cloud:** Silero VAD finds speech, Smart Turn decides when you've
  finished a sentence (rather than paused), and Whisper (`small.en`) turns it into text, all locally. The
  sound is never stored. Only what was said **to him** goes to the AI service, as with typing; anything
  else is dropped and logged only as a word count.
- **His own voice:** the robot page pauses the microphone while he speaks, so he doesn't answer himself.
- **Or wave:** facing him, wave a raised hand beside your head for a second or two (keep your face in view;
  walking up to him, or past him, doesn't count). He wakes as if you'd said
  "hey Rocky" ("👋 Rocky saw your wave" on screen, then "Question?"), and you just talk. After a wave he keeps
  listening only 20 seconds after each thing said (not 60), until someone says "hey Rocky": a wave may have been
  meant for someone else. This is worked out
  on the brain from the head camera's frames he already gets for faces; no picture goes anywhere. It only
  works when he'd listen anyway (awake, nobody driving, microphone on). `--no-wave` turns it off.
- The pipeline is ported from desk-robot. Models download once into `~/beam-brain/models`, pinned and
  checked; `--no-ears` on the brain turns listening off entirely.

## Step 3: seeing

Ask him anything he'd need to see ("what do you see?", "what am I holding?", "is the floor clear?") and he
takes **one picture** and answers from it. He chooses the camera: the **head** camera (forward, at head
height) or the **floor** camera (the floor just in front of his wheels).

- **Only when asked:** he gets a "look" tool, not a video feed. Questions that don't need eyes send no
  picture, and he takes at most 2 pictures per answer.
- **Shown in the room:** the robot screen shows **"📷 Rocky is looking"** (or "looking at the floor") for a
  few seconds each time a picture goes to the AI. Each driver's Rocky card shows it too
  ("📷 Rocky (AI) looked with the head camera").
- **Honest:** he describes only what's in the picture, says so when it's dark or unclear, and knows names
  only from the face recognition.
- **Asleep:** the cameras are off, so there's nothing to look with.
- **Speed:** about 4 s for an answer that needs a picture. On test pictures, DeepSeek V4.1 Flash was the
  quickest of the four models and as accurate as the others.
- **Privacy:** the picture (640 px wide from the head camera, 320 px from the floor camera) goes to the AI
  service with the question. It's not stored. `--no-eyes` on the brain turns sight off.

## Personality editor

The Rocky card on the driving page has a **Personality** section (click to open): the text that tells the AI
who he is and how he talks, which you can rewrite and **Save**. **Undo edits** goes back to what's saved,
**Default** to the original Rocky.

The default Rocky talks the way he does in the book: short and plain, a question ends with "question" ("You sleep
now, question?"), strong feeling is one word said three times ("good good good", rarely), "amaze" and "fist my
bump" now and then. Now and then he mentions home: Eridians have no eyes and know the world by sound, count in
sixes and build with xenonite. He uses only real numbers. "Fist my bump" is just words: his arm moves only when
someone asks for a gesture.

- **What you can change:** his character, his way of talking, his favourite words and the example replies (up
  to 4,000 characters). **What stays fixed:** where he lives (the robot), replies short enough to speak (at
  most 3 sentences, no lists or emoji), the emotion tag that sets his face (examples should start with one
  too, e.g. `[happy]`), staying honest about what he sees, and the home rules. He still answers to
  "hey Rocky", and his replies are still labelled "🤖 Rocky (AI)". The greetings he says to people he
  recognises aren't part of it (`GREETINGS` in `beambrain/rocky.py`).
- **For everyone:** a change applies to every driver and the room at once, and every driver sees "*name*
  changed Rocky's personality". The card shows who changed it last and when. He forgets the conversation so
  far, so his old replies don't pull him back to the old style.
- **Who may:** with a list of household drivers (`--home-drivers`, see Home Assistant below), only they may;
  without one, any driver may, like the voice switch.
- **Kept** across restarts in `~/beam-brain/data/rocky.json` (only when it differs from the default).
- **Privacy:** like the rest of his prompt, the text goes to the AI service with every message.

## Home Assistant

Ask him to switch, set or check something in the home ("hey Rocky, turn on the stove lamp", "is the kitchen
light on?") and he does it through Home Assistant, then confirms in his own words. Everything else is still
just conversation.

- **Who may:** anyone **in the room** (by voice), and only the **drivers you list**: typed chats from anyone
  else get no home tools, and he says he can't do it for them. Drivers are matched by their Tailscale
  **login** (which the robot server adds, not the page), since display names can be changed.
- **What he can reach:** only what you expose to Assist in HA (Settings → Voice assistants → Expose), as
  the HA user that owns his token. HA's tools are its standard Assist ones (turn on/off, lights, fans, media,
  states), so leave locks, alarms and garage doors unexposed.
- **Labelled as AI:** his HA user's name appears in HA's logbook, and each driver's Rocky card shows what
  he did, e.g. "🏠 Rocky (AI) → HassTurnOn Kitchen Stove Lamp ✓".
- **Speed:** about 3–5 s for a command. Use the device's exact HA name or give it an **alias** in HA
  ("Stove Lamp"); otherwise he looks the name up first, which takes a few seconds longer.
- **Privacy:** the AI service sees HA's list of tools and what the tools answer (device names and states)
  for the requests that use them.

Setup:

1. In HA, add the **Model Context Protocol Server** integration.
2. Create a non-admin HA user for him (e.g. "Rocky"), log in as it and create a **long-lived access token**
   on its profile page.
3. On the brain host, put the token in `~/beam-brain/ha.key` (`chmod 600`).
4. Add to `BEAM_BRAIN_ARGS` in `/etc/beam-brain.env`, then restart `beam-brain`:
   `--home-url http://<home-assistant>:8123/api/mcp --home-drivers <your Tailscale login>[,<another>]`

## Going places

With named places on the floor map (docs/ai-driving.md), he can be sent to them: "hey Rocky, go to the kitchen",
"go watch TV", "go to your charger". The same people who may switch things may send him (anyone in the room, and
the `--home-drivers`); for anyone else he says the driver does the moving.

- **Asked in the room, he always checks first.** He never moves straight off something he heard: he says
  "Going to kitchen. OK?" (always those words) and goes only if the next thing said, within 20 seconds, is a
  plain yes ("yes", "okay", "go ahead", "do it"). "No", "wait", "stop", anything else, or silence: he stays.
  This is done by the brain, not left to the AI: speech recognition picks up talk not meant for him (seen at
  home: a wave woke him in the middle of a conversation, and a sentence to someone else started a trip).
  A driver typing on the driving page is sending him on purpose, so typed trips start at once.
- **Not sure, he asks.** If he isn't sure what he heard or which place is meant, he asks first ("Kitchen, question?").
  Anything that makes no sense, he asks you to say again rather than guessing.
- **Hearing the names.** Speech recognition is told the place names, so it expects them (it helps with accents).
- **Stop.** While he drives himself nobody is at the controls, so saying **"stop"** in the room stops him at once,
  no name needed. So does any key or STOP on a driving page.
- He's labelled as the AI on every screen while he drives, and says when he's there (or that he couldn't get there).
  Listening is off while a driving page is open, so to talk to him, close the driving page.

## His arm

With a robot arm fitted (docs/arm.md), he can play its gestures when someone asks: "hey Rocky, wave". Only the
named gestures the robot knows (from the stow and back), for the same people who may send him places, never on his
own, and never while a person is at the controls. Any person's input stops him at once; the robot screen shows his
moves in purple.

## What he remembers

Ask him "remember that the bins go out on Thursday" and he keeps it ("I remember: bins go out Thursday."); ask
"forget about the bins", or "forget everything", and he drops it.

- **Only when asked.** He keeps nothing on his own: a fact is kept only when someone asks him to.
- **What is kept:** the fact in his own short words (at most 120 characters) and the day. Not who said it, not the
  sentence as spoken, no sound. At most 50 facts; when full he says so and keeps nothing more.
- **Who may:** the same people who may switch things and send him places: anyone speaking in the room, and the
  household's drivers (`--home-drivers`). Anyone else is told he can't keep that for them, and their messages
  don't carry the facts.
- **On the driving page:** **What he remembers**, under the personality, lists the facts with a ✕ for each and
  **Forget everything**. Only the household's drivers see it: the robot sends the list to the page that asked,
  not to every driver.
- **Where:** `rocky-facts.json` in the brain's data folder. Never in a log (the log says only that a fact was kept
  or forgotten), never in the repo or its public copy.
- **Privacy:** the facts go to the AI service with the messages of the people who may use them, like the rest of
  what's said to him. His spoken reply ("I remember: …") appears in the Rocky log on every driver's page, like all
  his replies.

## Home numbers: air, temperature, plants

"How is the air?", "How warm is it inside?", "What's it like outside?", "Do the plants need water?": with a
table of sensors on the brain, he reads them from Home Assistant when asked, by entity ID through HA's REST API
with his token. Nothing has to be exposed to Assist, renamed or moved to another area, so dashboards and
automations are untouched, and a sensor's area can't confuse him (the weather sitting in a room, say).

- **The table:** `home-numbers.json` in the brain's data folder: the air sensors (with verdict bands you can
  tune: CO2, fine dust, TVOC), the temperature sensors by room, the outside temperature and sky (the weather
  service's, for the city), and the plants (soil moisture and a "last watered" date). Entity IDs can carry
  people's names, so the file stays on the brain: never in the repo, its public copy, a log or a doc. Without it
  there's no tool. The shape is at the top of `beambrain/home_numbers.py`.
- **Honest:** a sensor that's unavailable or gone is "sensor not answering", never a number; if HA doesn't answer
  at all, he says so. Days since watering are counted by the brain, in the home's time zone.
- **Who:** the same people as the home tools (the room and the household's drivers). Read fresh each time; nothing
  is polled or kept.

## Where he went today

He keeps a diary of his own moves, so he can answer "where did you go today?":
- **One line per AI trip** when it ends: the time, from where to where (the map's place names), how it ended
  (arrived, docked, stopped by a person, gave up and why) and the metres: "09:12 dock to kitchen, arrived, 5.6 m".
- **One line per arm gesture he played** ("10:05 arm gesture: wave"). Gestures played from the driving page aren't
  in it.
- **One line per spell of a person driving him:** when it began and the metres, nothing else (a driver's route has
  no place names). Pauses under a minute are the same spell; under half a metre isn't written.
- **No people:** never who asked, who drove or who was where. It's about the robot.
- **Kept:** today and yesterday, 100 lines at most, in `rocky-diary.json` in the brain's data folder; never in a
  log, never in the repo or its public copy.
- **Who it's for:** today's lines (the last 10) go into his notes only for the people who may send him places.

## Who is where (room presence)

A place can name the Home Assistant **presence sensors** in its room (an mmWave radar's occupancy sensor such as
the Seeed MR60BHA2 kit's "Person Information", a motion sensor, anything `binary_sensor.…` that is on when
someone is there). The brain then reads them every 5 seconds and:

- shows **👤 here** next to that place on the driving page's Places list, and on the map;
- tells Rocky which places someone is at, so "hey Rocky, where is everyone?", "come find me" and
  "go to whoever is home" work: he picks that place and asks "Going to kitchen. OK?" as for any trip.
  If several have someone he asks which.
  Only for the people who may send him places; a stranger driving gets nothing about it.

Set up:

1. The brain needs the Home Assistant connection (`--home-url` and `ha.key`, above). HA lets that user read the
   sensors' states even when they aren't exposed to Assist.
2. On the driving page, in **📍 Places**, press **👤?** next to a place and type the sensor's entity id
   (HA: Settings → Devices → the sensor → its presence entity → ⚙ → Entity ID). Several, with commas.
   👤 means no one is there now, 👤… that HA isn't answering or the sensor is unavailable.

Only rooms that are places count: a sensor elsewhere (a bathroom, a bedroom) is never read. Which rooms have
someone in them is never written to the brain's log, only how many sensors it reads and whether HA answers.
The sensors' other readings (breathing and heart rate on the MR60BHA2) are never read. Rocky's AI provider does
get "someone at: kitchen" with what he's asked, like the place names. Sensors can be slow or wrong, and they
can't tell who is there.

## How it works

```
 driving page ──"chat"──▶ robot server ──(adds the driver's name)──▶ brain (beambrain/rocky.py)
                                                                       │ AI service: reply + emotion tag
 robot screen ◀── "face": thinking, then "say": text + emotion + voice ◀┘
 driving pages ◀── "rocky": the exchange
```

Every reply starts with an emotion tag (`[happy] It work. Good good good.`) that sets the face; the brain
removes it, any hidden thinking and markdown, and cuts the reply to 3 sentences before it's spoken.

To change him: the personality editor on the driving page (above), or its default, `PERSONALITY` in
`beambrain/rocky.py`, where the fixed rest of his prompt is too; the faces are the `PACK` in
`beamctl/web/rocky-face.js`. The AI model is the brain's `--ai-model` (DeepSeek V4.1 Flash by default).
