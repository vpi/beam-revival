// Runs the phone panel's real script with a made-up page, clock and WebSocket (see test_pages.py).
// Usage: node panel_link.js panel.js
const fs = require("fs"), vm = require("vm"), assert = require("assert");

function page() {
  let now = 1e9, seq = 0;
  const timers = new Map(), els = new Map(), socks = [], docEvents = {};
  const el = () => ({ textContent: "", className: "", handlers: {}, dataset: {}, disabled: false,
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener(k, f) { this.handlers[k] = f; } });
  const get = (id) => { if (!els.has(id)) els.set(id, el()); return els.get(id); };
  class WS {
    constructor() { this.readyState = 0; this.sent = []; socks.push(this); }
    send(x) { this.sent.push(JSON.parse(x).type); }
    close(code = 1006) { if (this.readyState < 2) { this.readyState = 3; if (this.onclose) this.onclose({ code }); } }
    open() { this.readyState = 1; if (this.onopen) this.onopen(); }
    status(asleep) { this.onmessage({ data: JSON.stringify({ type: "status", sleep: { asleep } }) }); }
  }
  const document = { getElementById: get, querySelectorAll: () => [], createElement: () => ({ getContext: () => ({}) }),
    body: el(), documentElement: el(), visibilityState: "visible", addEventListener: (k, f) => { docEvents[k] = f; } };
  const add = (f, ms, every) => { timers.set(++seq, { f, at: now + (ms || 0), every }); return seq; };
  class FakeDate extends Date { static now() { return now; } }
  vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), {
    document, WebSocket: WS, Date: FakeDate, URLSearchParams, console, Promise, Map, Math, JSON,
    location: { search: "", protocol: "http:", host: "localhost:8080" }, navigator: { mediaDevices: {} },
    setTimeout: (f, ms) => add(f, ms), setInterval: (f, ms) => add(f, ms, ms),
    clearTimeout: (id) => timers.delete(id), clearInterval: (id) => timers.delete(id) });
  const live = () => socks[socks.length - 1];
  return {
    socks, live, get,
    run(ms, each) {                                  // time passes and timers fire
      for (const end = now + ms; now < end;) {
        now += 100;
        for (const [id, t] of [...timers]) if (t.at <= now) { if (t.every) t.at = now + t.every; else timers.delete(id); t.f(); }
        if (each) each();
      }
    },
    freeze(ms) { now += ms; },                       // Android froze the page: time passes, no timer fires
    show() { document.visibilityState = "visible"; docEvents.visibilitychange(); },
    tapWake() { get("wakeBtn").handlers.click(); },
  };
}
const wakes = (p) => p.socks.reduce((n, s) => n + s.sent.filter((t) => t === "wake").length, 0);
const tests = {
  "a live link is left alone"() {
    const p = page(); p.live().open();
    p.run(60000, () => p.live().status(true)); p.show();
    assert.equal(p.socks.length, 1);
  },
  "frozen, then the screen comes on: a silent link is replaced at once"() {
    const p = page(); p.live().open(); p.live().status(true);
    p.freeze(3600e3); p.show();
    assert.equal(p.socks.length, 2); assert.equal(p.socks[0].readyState, 3);
  },
  "a silent link is replaced without any event too, and so is one that hangs connecting"() {
    const p = page(); p.live().open(); p.live().status(true);
    p.run(8000); assert.equal(p.socks.length, 2);
    p.run(8000); assert.ok(p.socks.length >= 3);
    p.live().open(); p.live().status(true);
    assert.equal(p.get("sub").textContent, "Nobody is connected");
  },
  "a closed link is retried once, not twice"() {
    const p = page(); p.live().open(); p.live().close(); p.show(); p.run(1700);
    assert.equal(p.socks.length, 2);
  },
  "replaced by another panel: quiet until this page is looked at"() {
    const p = page(); p.live().open(); p.live().close(4000); p.run(30000);
    assert.equal(p.socks.length, 1);
    p.show(); assert.equal(p.socks.length, 2);
  },
  "Wake up on a live link is sent at once"() {
    const p = page(); p.live().open(); p.live().status(true); p.tapWake();
    assert.equal(wakes(p), 1); assert.equal(p.get("wakeBtn").textContent, "Waking up…");
    p.live().status(false); assert.equal(p.get("wakeBtn").textContent, "☀️ Wake up");
  },
  "Wake up on a dead link reconnects, then is sent once"() {
    const p = page(); p.live().open(); p.live().status(true); p.freeze(3600e3); p.tapWake();
    assert.equal(wakes(p), 0); assert.equal(p.get("wakeBtn").textContent, "Reconnecting…");
    p.live().open(); assert.equal(wakes(p), 1); assert.deepEqual(p.live().sent, ["wake"]);
    p.live().close(); p.run(1700); p.live().open(); assert.equal(wakes(p), 1);
  },
  "Wake up isn't sent long after the tap"() {
    const p = page(); p.live().open(); p.live().close(); p.tapWake();
    p.run(25000); assert.equal(p.get("wakeBtn").textContent, "☀️ Wake up");
    p.live().open(); assert.equal(wakes(p), 0);
    const f = page(); f.live().open(); f.live().close(); f.tapWake(); f.freeze(60000); f.live().open();
    assert.equal(wakes(f), 0);
  },
};
let bad = 0;
for (const [name, t] of Object.entries(tests)) try { t(); console.log("ok  ", name); } catch (e) { bad++; console.log("FAIL", name, "-", e.message.split("\n")[0]); }
process.exit(bad ? 1 : 0);
