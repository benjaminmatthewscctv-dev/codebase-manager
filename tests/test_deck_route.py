"""A request that is for the cyberdeck is handed to the cyberdeck's own dispatcher (deckroute.py).

The deck in these tests is the real deck dispatcher (AI-Cyberdeck/pi/deckdispatch/deckdispatch.py) served on a local
port, with a scripted model behind it and a pretend deck app: both ends of the hand-over are the real code.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder; the manager's own data is not touched.
"""
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DECK_SRC = Path(__file__).resolve().parent.parent.parent / "AI-Cyberdeck" / "pi" / "deckdispatch"
sys.path.insert(0, str(DECK_SRC))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import capacity, config, deckroute, dispatch  # noqa: E402

try:
    import deckdispatch as D  # noqa: E402
except ImportError:
    D = None

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, deckroute.POLL_S)
_tmp = None
INFO = [{"name": "small:9b", "size": 6 * GB, "params": "9.7B", "caps": ["completion", "tools"]},
        {"name": "coder:14b", "size": 8 * GB, "params": "14.8B", "caps": ["completion", "tools"]}]


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


def _probe(cfg, fresh=False):
    return {"threads": 16, "card": "test card",
            "memory": {"ram_total": 64 * GB, "ram_free": 32 * GB, "commit_limit": 84 * GB, "commit_free": 20 * GB},
            "vram": {"total": 16 * GB, "known": True, "used": 5 * GB, "ours": 0, "servers": 0, "others": 5 * GB,
                     "spilled": 0, "holders": []},
            "ollama": {"parallel": 1, "source": "test", "runners": []}}


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    capacity.probe = _probe
    deckroute.POLL_S = 0.02


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, deckroute.POLL_S = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def wait_for(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def new_dispatcher(deck=None):
    d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": {}, "deck": deck or {}})
    d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto")
    d.availability = lambda: {"claude": {"available": True, "why": ""}, "gemini": {"available": True, "why": ""},
                              "local": {"available": True, "why": "", "models": [m["name"] for m in INFO],
                                        "tools": [m["name"] for m in INFO], "info": INFO}}
    d.projects = lambda: {}
    d._hub_consider = lambda kind: None
    d._route = lambda task: (_ for _ in ()).throw(AssertionError("the router was asked about a deck request"))
    return d


class Wants(unittest.TestCase):
    CFG = {"deck": {"url": "http://100.100.233.56:8145", "token": "t"}}

    def test_requests_for_the_deck(self):
        for text in ("I need the cyberdeck to browse the internet for ways to enhance the map",
                     "have the deck restart the map stream", "on the cyberdeck, what is plugged into USB?",
                     "Cyberdeck, where are you", "tell the cyber deck to stop navigation",
                     "send a text over the LoRa radio saying I'm ten minutes out",
                     "use the LoRa radio to message the other radio", "the deck should switch to covert mode"):
            self.assertTrue(deckroute.wants(text, self.CFG), text)

    def test_requests_that_stay_on_this_pc(self):
        for text in ("fix the failing test in the AI-Cyberdeck project", "what does the cyberdeck firmware folder hold",
                     "on this PC, summarise the cyberdeck notes", "rebuild the code index",
                     "how big is a deck of cards", "in the workroom, change how the deck app starts on the cyberdeck"):
            self.assertFalse(deckroute.wants(text, self.CFG), text)

    def test_no_deck_set_up_means_nothing_is_handed_over(self):
        self.assertFalse(deckroute.wants("have the deck restart the map stream", {}))
        self.assertFalse(deckroute.wants("have the deck restart the map stream", {"deck": {"url": "http://x", "token": ""}}))
        self.assertFalse(deckroute.wants("have the deck restart the map stream", {"deck": {"url": "http://x", "token": "t", "enabled": False}}))

    def test_the_token_file_is_laid_over_the_config(self):
        (config.DATA / "dispatch").mkdir(parents=True, exist_ok=True)
        p = config.DATA / "dispatch" / "deck.json"
        p.write_text(json.dumps({"url": "http://100.1.2.3:8145/", "token": "from-file", "junk": 1}), encoding="utf-8")
        try:
            self.assertEqual(deckroute.settings({"deck": {"url": "http://old", "enabled": True}}),
                             {"url": "http://100.1.2.3:8145", "token": "from-file", "enabled": True})
        finally:
            p.unlink()


@unittest.skipIf(D is None, "the deck dispatcher's source is not next to this repository")
class HandOver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="deck-test-")
        self.script, self.seen = [], []

        def post(url, body, timeout):
            self.seen.append(dict(body, messages=list(body.get("messages") or [])))
            step = self.script.pop(0)
            return step(body) if callable(step) else step

        def get(url, timeout=5):
            return {"backends": {"home": {"alive": True}, "local": {"alive": True}}, "local_model": "3b", "busy": ""}

        class Tools(D.Tools):
            def moving(self_):
                return False

            def t_web_search(self_, query):
                return {"ok": True, "results": [{"title": "Vector tiles", "url": "https://example.org/v", "snippet": "faster"}]}

        cfg = {"data": self.tmp}
        self.deck = D.Dispatcher(cfg, tools=Tools(cfg), brains=D.Brains(cfg, post=post, get=get, mem_free_mb=lambda: 6000))
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), D.make_handler(self.deck, "deck-token"))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]

        class Far(self.srv.RequestHandlerClass):                 # the PC is never "this Pi": the token must carry it
            def _ok(self_):
                self_.client_address = ("100.101.188.108", 1)
                return super()._ok()
        self.srv.RequestHandlerClass = Far
        self.d = new_dispatcher({"url": self.url, "token": "deck-token"})

    def tearDown(self):
        self.srv.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def say(text):
        return {"choices": [{"message": {"content": text}}]}

    @staticmethod
    def call(name, args):
        return {"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}

    def test_the_deck_does_it_and_this_pc_follows(self):
        self.script[:] = [self.call("web_search", {"query": "improve maplibre map"}),
                          self.say("Two ideas: vector tiles and a leaner style.")]
        t = self.d.submit("I need the cyberdeck to browse the internet for ways to enhance the map")
        self.assertTrue(wait_for(lambda: self.d.tasks[t["id"]]["state"] in ("done", "failed")), self.d.tasks[t["id"]])
        task = self.d.tasks[t["id"]]
        self.assertEqual((task["state"], task["result"]), ("done", "Two ideas: vector tiles and a leaner style."))
        self.assertEqual((task["plan"]["kind"], task["plan"]["scope"], task["plan"]["target"]), ("deck", "read", "the cyberdeck"))
        self.assertIn("names the cyberdeck", task["plan"]["router"])
        there = self.deck.list(1)[0]
        self.assertEqual(self.deck.get(there["id"])["actor"], "pc:local")
        # the model the deck used is this PC's pick for that kind of job, named in the hand-over
        self.assertEqual(self.seen[0]["model"], "home:" + task["plan"]["deck"]["model"])
        self.assertTrue(task["plan"]["deck"]["model"])
        self.assertTrue(self.deck.brains.picks, "the PC's picks for the other kinds of job did not arrive")
        texts = [e["text"] for e in task["events"]]
        self.assertTrue(any(x.startswith("Deck: web_search") for x in texts), texts)
        self.assertFalse(any("Vector tiles" in x for x in texts), "tool output was copied into the PC's task")
        self.assertIn("Done on the cyberdeck", task["status"])

    def test_a_failure_there_is_a_failure_here(self):
        self.script[:] = []                                       # the deck's model has nothing to say
        t = self.d.submit("have the deck restart the map stream")
        self.assertTrue(wait_for(lambda: self.d.tasks[t["id"]]["state"] in ("done", "failed")))
        task = self.d.tasks[t["id"]]
        self.assertEqual(task["state"], "failed")
        self.assertIn("on the cyberdeck", task["error"])

    def test_cancelling_here_cancels_there(self):
        gate = threading.Event()
        self.script[:] = [lambda body: (gate.wait(5), self.say("late"))[1]]
        t = self.d.submit("have the deck think for a long time")
        self.assertTrue(wait_for(lambda: self.d.tasks[t["id"]]["state"] == "running" and self.deck.list(1)))
        self.d.cancel(t["id"], {"actor": "local", "route": "local"})
        there = self.deck.list(1)[0]["id"]
        self.assertTrue(wait_for(lambda: self.deck.get(there).get("_cancel")), "the deck was not told to stop")
        gate.set()
        self.assertTrue(wait_for(lambda: self.deck.get(there)["state"] == "cancelled"))
        self.assertEqual(self.d.tasks[t["id"]]["state"], "cancelled")

    def test_a_wrong_token_or_a_deck_that_is_off_fails_plainly(self):
        d = new_dispatcher({"url": self.url, "token": "wrong"})
        t = d.submit("have the deck restart the map stream")
        self.assertTrue(wait_for(lambda: d.tasks[t["id"]]["state"] == "failed"))
        self.assertIn("did not take it", d.tasks[t["id"]]["error"])
        d = new_dispatcher({"url": "http://127.0.0.1:9", "token": "x"})
        t = d.submit("have the deck restart the map stream")
        self.assertTrue(wait_for(lambda: d.tasks[t["id"]]["state"] == "failed", 15))
        self.assertIn("Is the deck on", d.tasks[t["id"]]["error"])

    def test_not_over_the_website_or_the_home_network(self):
        for route in ("web", "lan"):
            t = self.d.submit("have the deck restart the map stream", actor="device:phone", route=route)
            self.assertTrue(wait_for(lambda: self.d.tasks[t["id"]]["state"] == "failed"))
            self.assertIn("controls the cyberdeck", self.d.tasks[t["id"]]["error"])
        self.assertEqual(self.deck.list(5), [], "a request from the website reached the deck")
        self.script[:] = [self.say("ok")]
        t = self.d.submit("have the deck say ok", actor="device:phone", route="tailscale")
        self.assertTrue(wait_for(lambda: self.d.tasks[t["id"]]["state"] == "done"))
        self.assertEqual(self.deck.get(self.deck.list(1)[0]["id"])["actor"], "pc:device:phone")

    def test_an_explicit_choice_of_executor_keeps_it_here(self):
        d = new_dispatcher({"url": self.url, "token": "deck-token"})
        asked = []
        d._route = lambda task: (asked.append(task["text"]), ({"reply": "Staying on the PC."}, "test"))[1]
        d.submit("have the deck restart the map stream", executor="claude")
        self.assertTrue(wait_for(lambda: asked))
        self.assertEqual(self.deck.list(5), [])


if __name__ == "__main__":
    unittest.main()
