"""The Office: live 4-agent workspace snapshot (cbm/office.py)."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import interiors, office  # noqa: E402


class _FakeDispatch:
    def __init__(self, tasks):
        self.lock = threading.Lock()
        self.tasks = {t["id"]: t for t in tasks}
        self.settings = {"level": 1}

    def _web(self):
        return True


class _App:
    cfg = {"port": 8765}


class OfficeSnapshot(unittest.TestCase):
    def test_caps_concurrent_office_desks_at_four_and_overflows_to_queue(self):
        now = time.time()
        tasks = [
            {"id": f"t-{i}", "text": f"Job {i}", "state": "running", "status": f"Working {i}",
             "started": now - i, "created": now - i, "plan": {"executor": "local", "model": "qwen3:14b"}}
            for i in range(1, 6)
        ]
        tasks.append({"id": "t-done", "text": "Finished chat", "state": "done", "say": "All set!",
                      "updated": now - 10, "created": now - 20, "plan": {"executor": "claude"}})
        fake = _FakeDispatch(tasks)
        with mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                mock.patch.object(office.assign, "live", lambda: []):
            snap = office.snapshot(_App, {"actor": "local"})
        self.assertEqual(snap["max_agents"], 4)
        self.assertEqual(len(snap["slots"]), 4)
        self.assertEqual((snap["summary"]["running"], snap["summary"]["idle"]), (4, 0))
        self.assertEqual(len(snap["queued"]), 1)
        self.assertTrue(any(c["task_id"] == "t-done" for c in snap["chats"]))

    def test_idle_desks_and_broadcast_note(self):
        import tempfile
        fake = _FakeDispatch([])
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []):
                office._lounge_loaded = False
                office._lounge.update(enabled=True, turn=0, pending_query="", pending_topic="", messages=[], ideas=[])
                r = office.note(_App, {"text": "Standup in 5", "reply": False}, {"actor": "local"})
                self.assertTrue(r["ok"])
                snap = office.snapshot(_App, {"actor": "local"})
        self.assertEqual((snap["summary"]["running"], snap["summary"]["idle"]), (0, 4))
        self.assertTrue(all(s["state"] == "idle" for s in snap["slots"]))
        self.assertTrue(any(m["text"] == "Standup in 5" for m in snap["comms"]))

    def test_idle_lounge_inter_agent_dialogue_web_research_and_ideas(self):
        import tempfile
        fake = _FakeDispatch([])
        replies = iter([
            {
                "to": "Nova",
                "say": "Nova, I spotted strong demand for an automated invoice-reconciliation CLI for freelancers.",
                "web_query": "freelancer invoice automation SaaS pricing",
                "idea": {
                    "title": "InvoicePulse CLI",
                    "summary": "Auto-reconciles Stripe/PayPal payouts with local accounting CSVs.",
                    "model": "$15/mo solo subscription",
                    "est_revenue": "$800-$2,500/mo",
                    "effort": "low",
                    "next_step": "Build a Python prototype parsing Stripe exports and validate on Reddit r/freelance.",
                },
            },
            {
                "to": "Koda",
                "say": "Atlas's idea is super buildable in a weekend. Koda, can we price a $29 one-time license too?",
                "web_query": "",
                "idea": {
                    "title": "InvoicePulse CLI",
                    "summary": "Auto-reconciles Stripe/PayPal payouts with local accounting CSVs + one-time license tier.",
                    "model": "$15/mo or $29 lifetime",
                    "est_revenue": "$1,000-$3,000/mo",
                    "effort": "low",
                    "next_step": "Ship MVP landing page + Gumroad checkout.",
                },
            },
        ])
        fake_web = [{"title": "Indie SaaS Report", "url": "https://example.com/saas", "snippet": "Solo B2B tools average $19/mo."}]
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", side_effect=lambda *a, **kw: next(replies)), \
                    mock.patch.object(office.webtools, "search", return_value=fake_web):
                office._lounge_loaded = False
                office._lounge.update(enabled=True, turn=0, pending_query="", pending_topic="", messages=[], ideas=[])

                r1 = office.step_lounge(_App)
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["message"]["from"], "Atlas")
                self.assertEqual(r1["message"]["to"], "Nova")
                self.assertEqual(r1["message"]["kind"], "research")
                self.assertEqual(r1["idea"]["title"], "InvoicePulse CLI")
                self.assertTrue(r1["idea"]["sources"])

                # Second turn should rotate speaker and refine the existing idea (votes == 2)
                r2 = office.step_lounge(_App)
                self.assertTrue(r2["ok"])
                self.assertNotEqual(r2["message"]["from"], "Atlas")
                self.assertEqual(r2["idea"]["votes"], 2)

                # Snapshot exposes lounge state & ideas
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertTrue(snap["lounge"]["enabled"])
                self.assertEqual(len(snap["lounge"]["ideas"]), 1)

                # Toggle off & dismiss idea
                t_res = office.lounge_action(_App, {"action": "toggle", "enabled": False}, {"actor": "local"})
                self.assertFalse(t_res["enabled"])
                d_res = office.lounge_action(_App, {"action": "dismiss", "idea_id": r1["idea"]["id"]}, {"actor": "local"})
                self.assertTrue(d_res["removed"])
                self.assertEqual(len(office._lounge["ideas"]), 0)

    def test_lounge_pauses_when_all_four_agents_are_busy(self):
        now = time.time()
        busy_tasks = [
            {"id": f"t-{i}", "text": f"Job {i}", "state": "running", "status": "Running",
             "started": now - i, "created": now - i, "plan": {"executor": "local"}}
            for i in range(4)
        ]
        fake = _FakeDispatch(busy_tasks)
        with mock.patch.object(office.dispatch, "get", lambda cfg: fake):
            office._lounge_loaded = True
            office._lounge["enabled"] = True
            r = office.step_lounge(_App)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "agents_busy")

    def test_agents_can_reorganize_room_layout_with_clamping_and_extras(self):
        import tempfile
        fake = _FakeDispatch([])
        reply = {
            "to": "Office",
            "say": "I turned the room into a Trading War Room with a live monitor wall!",
            "web_query": "",
            "idea": None,
            "layout": {
                "name": "Trading War Room",
                "note": "Side-by-side desks facing the live telemetry wall.",
                "desks": [
                    {"x": 0.2, "y": 0.35}, {"x": 0.4, "y": 0.35},
                    {"x": 0.6, "y": 0.35}, {"x": 0.99, "y": 0.35},  # x=0.99 clamps to 0.87
                ],
                "huddle": {"x": 0.5, "y": 0.68, "label": "WAR TABLE"},
                "extras": [
                    {"kind": "monitor_wall", "x": 0.5, "y": 0.16, "label": "Market Wall"},
                    {"kind": "plant", "x": 0.12, "y": 0.82, "label": "Palm"},
                    {"kind": "invalid_item", "x": 0.5, "y": 0.5, "label": "Ignore"},
                ],
            },
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=reply), \
                    mock.patch.object(office.webtools, "search", return_value=[]):
                office._lounge_loaded = False
                office._lounge.update(enabled=True, turn=0, pending_query="", pending_topic="", messages=[], ideas=[])
                r = office.step_lounge(_App)
                self.assertTrue(r["ok"])
                self.assertEqual(r["message"]["kind"], "layout")
                self.assertEqual(r["layout"]["name"], "Trading War Room")
                self.assertEqual(r["layout"]["desks"][3]["x"], 0.87)
                self.assertEqual(len(r["layout"]["extras"]), 2)
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertEqual(snap["lounge"]["layout"]["name"], "Trading War Room")

    def test_custom_object_workshop_gifting_drag_move_and_tamagotchi_care(self):
        import tempfile
        fake = _FakeDispatch([])
        craft_reply = {
            "label": "Neon Fish Tank",
            "emoji": "🐠",
            "say": "Built a glowing neon fish tank for Nova's corner!",
            "effect": "cozy",
            "x": 0.32,
            "y": 0.64,
            "shapes": [
                {"type": "rect", "x": -18, "y": -10, "w": 36, "h": 20, "fill": "#0f2942", "stroke": "#38bdf8", "glow": True},
                {"type": "circle", "x": -5, "y": 0, "r": 4, "fill": "#f97316", "stroke": "", "glow": False},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=craft_reply):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                # 1. Craft a custom item & gift it to Nova
                res = office.lounge_action(
                    _App,
                    {"action": "craft", "item": "neon fish tank", "gift_to": "Nova", "sync": True},
                    {"actor": "local"},
                )
                self.assertTrue(res["ok"])
                item = res["item"]
                self.assertEqual(item["kind"], "custom")
                self.assertEqual(item["label"], "Neon Fish Tank")
                self.assertEqual(item["gifted_to"], "Nova")
                self.assertEqual(len(item["shapes"]), 2)
                self.assertIn("Neon Fish Tank", office._lounge["pets"]["Nova"]["gifts"])
                self.assertGreater(office._lounge["pets"]["Nova"]["bond"], 35)

                # 2. Built object is organized on Nova's personal bookcase, and can be deleted via remove_craft
                self.assertTrue(any(e.get("id") == item["id"] for e in office._lounge["pets"]["Nova"]["crafted_items"]))
                mv = office.lounge_action(_App, {"action": "move_item", "item_id": "item-plant1", "x": 0.44, "y": 0.55}, {"actor": "local"})
                self.assertTrue(mv["ok"])
                self.assertEqual((mv["item"]["x"], mv["item"]["y"]), (0.44, 0.55))

                # 3. Tamagotchi care actions boost vitals & XP
                office._lounge["pets"]["Atlas"]["energy"] = 50
                c = office.lounge_action(_App, {"action": "care", "agent": "Atlas", "care": "coffee", "reply": False}, {"actor": "local"})
                self.assertTrue(c["ok"])
                self.assertEqual(c["pet"]["energy"], 74)
                self.assertEqual(c["pet"]["activity"], "coffee")

                # 4. Direct 1-on-1 talk boosts bond & logs owner message addressed to Vega
                t = office.lounge_action(_App, {"action": "talk", "agent": "Vega", "text": "How are you feeling?", "reply": False}, {"actor": "local"})
                self.assertTrue(t["ok"])
                self.assertEqual(t["item"]["to"], "Vega")
                self.assertGreater(office._lounge["pets"]["Vega"]["bond"], 35)

                # 5. Snapshot exposes pets & per-agent bookcase items, and remove_craft deletes them cleanly
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertIn("Nova", snap["lounge"]["pets"])
                self.assertTrue(any(e.get("id") == item["id"] for e in snap["lounge"]["pets"]["Nova"]["crafted_items"]))
                rm = office.lounge_action(_App, {"action": "remove_craft", "agent": "Nova", "item_id": item["id"]}, {"actor": "local"})
                self.assertTrue(rm["ok"] and rm["removed"])
                self.assertFalse(any(e.get("id") == item["id"] for e in office._lounge["pets"]["Nova"]["crafted_items"]))

    def test_tomagyattchi_wild_mode_provoke_and_party(self):
        import tempfile
        fake = _FakeDispatch([])
        wild_reply = {
            "to": "Owner",
            "say": "Bro really poked me during my break? Bold talk from someone with 47 open browser tabs.",
            "stunt": "roast",
            "web_query": "",
            "idea": None,
            "layout": None,
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=wild_reply):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, tomagyattchi=False, turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                t = office.lounge_action(_App, {"action": "tomagyattchi", "enabled": True, "kickoff": False}, {"actor": "local"})
                self.assertTrue(t["ok"])
                self.assertTrue(t["tomagyattchi"])

                # Provoke sets roasting activity
                pr = office.lounge_action(_App, {"action": "care", "agent": "Koda", "care": "provoke", "reply": False}, {"actor": "local"})
                self.assertTrue(pr["ok"])
                self.assertEqual(pr["pet"]["activity"], "roasting")

                # Party hypes the whole office
                pt = office.lounge_action(_App, {"action": "care", "agent": "Atlas", "care": "party", "reply": False}, {"actor": "local"})
                self.assertTrue(pt["ok"])
                self.assertEqual(office._lounge["pets"]["Vega"]["activity"], "party")

                # Wild lounge step emits kind='wild' and stunt='roast'
                r = office.step_lounge(_App, force=True, target_agent="Koda")
                self.assertTrue(r["ok"])
                self.assertEqual(r["message"]["kind"], "wild")
                self.assertEqual(r["stunt"], "roast")
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertTrue(snap["lounge"]["tomagyattchi"])

    def test_periodic_agent_briefings_and_dispatcher_debrief_context(self):
        import tempfile
        now = time.time()
        tasks = [{
            "id": "t-bp1",
            "text": "Draft a SaaS business plan for local AI automation",
            "state": "running",
            "status": "Analyzing unit economics",
            "started": now - 60,
            "created": now - 60,
            "plan": {"executor": "local", "project": "Ventures"},
            "events": [
                {"kind": "tool", "text": "web_search: SMB AI automation pricing"},
                {"kind": "status", "text": "Drafting revenue model section"},
            ],
        }]
        fake = _FakeDispatch(tasks)
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake):
                office._lounge_loaded = False
                office._last_briefing_sig = ""
                office._lounge.update(
                    enabled=True, tomagyattchi=False, turn=0, pending_query="", pending_topic="",
                    messages=[{"from": "Atlas", "to": "Nova", "text": "Our pricing tier should start at $29/mo."}],
                    ideas=[{"id": "idea-1", "title": "AutoDesk AI", "summary": "Local workflow bot for shops",
                            "model": "$29/mo", "est_revenue": "$1.5k-$4k/mo", "next_step": "Ship landing page",
                            "proposed_by": "Atlas", "votes": 2}],
                    briefings=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                br = office.record_briefing(_App, kind="periodic")
                self.assertIsNotNone(br)
                self.assertIn("Draft a SaaS business plan", br["summary"])
                self.assertIn("AutoDesk AI", br["summary"])

                # Duplicate periodic briefing with unchanged state is skipped
                self.assertIsNone(office.record_briefing(_App, kind="periodic"))

                # Debrief context gives the Dispatcher rich live detail
                ctx_txt = office.briefing_context(_App.cfg)
                self.assertIn("AutoDesk AI", ctx_txt)
                self.assertIn("Drafting revenue model section", ctx_txt)
                self.assertIn("Atlas -> Nova", ctx_txt)

                # On-demand debrief endpoint returns full structured response
                db = office.debrief(_App)
                self.assertTrue(db["ok"])
                self.assertIn("AutoDesk AI", db["text"])
                self.assertGreaterEqual(len(db["briefings"]), 2)

    def test_debrief_query_not_routed_to_ulefone_and_recovers_tool_call_error(self):
        import io
        from cbm import dispatch as disp_mod
        d = disp_mod.Dispatcher.__new__(disp_mod.Dispatcher)
        d.cfg = {"root": "D:\\"}
        d.lock = threading.Lock()
        d.projects = lambda: {"ulefone": {"root": "D:\\ulefone"}}
        d._event = lambda *a, **kw: None

        q = "Check in with the agents and get a high level debrief of the business idea"
        self.assertFalse(d._is_order(q))
        fake_hits = [{"project": "ulefone", "text": "MediaTek Download Agent"}]
        av = {"claude": {"available": False}, "gemini": {"available": False}, "local": {"available": True}}
        plan = d._heuristic(q, fake_hits, av)
        self.assertIsNone(plan["project"])
        self.assertEqual(plan["executor"], "dispatcher")
        self.assertTrue(plan.get("reply"))

        # Verify _ollama_stream recovers from in-stream "expected '{' in tool call"
        class _FakeResp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        calls = []
        def _fake_open(req, timeout=600):
            body = office.json.loads(req.data.decode("utf-8"))
            calls.append(body)
            if "tools" in body:
                return _FakeResp(b'{"error":"expected \'{\' in tool call"}\n')
            return _FakeResp(b'{"message":{"content":"Recovered clean debrief answer."},"done":true}\n')

        task = {"id": "t-rec", "state": "running"}
        hold = {}
        with mock.patch.object(disp_mod._OPENER, "open", side_effect=_fake_open):
            txt, tcalls = d._ollama_stream(
                task,
                {"model": "qwen4", "messages": [{"role": "user", "content": "hi"}], "tools": [{"type": "function"}]},
                time.time() + 60, io.StringIO(), hold, lambda n: None,
            )
        self.assertEqual(txt, "Recovered clean debrief answer.")
        self.assertEqual(tcalls, [])
        self.assertEqual(len(calls), 2)
        self.assertNotIn("tools", calls[1])

    def test_fpv_move_furniture_persists_desks_and_huddle(self):
        import tempfile
        fake = _FakeDispatch([])
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                r1 = office.lounge_action(
                    _App,
                    {"action": "move_furniture", "target": "desk:1", "x": 0.61, "y": 0.42, "by": "Nova"},
                    {"actor": "local"},
                )
                self.assertTrue(r1["ok"])
                self.assertEqual((r1["moved"]["x"], r1["moved"]["y"]), (0.61, 0.42))
                self.assertEqual(office._lounge["layout"]["arranged_by"], "Nova")

                r2 = office.lounge_action(
                    _App,
                    {"action": "move_furniture", "target": "huddle", "x": 0.99, "y": 0.50, "by": "Atlas"},
                    {"actor": "local"},
                )
                self.assertTrue(r2["ok"])
                self.assertEqual(r2["moved"]["x"], 0.82)  # safely clamped inside room bounds

    def test_room_style_customization_and_dispatcher_visit_on_checkins(self):
        import tempfile
        fake = _FakeDispatch([])
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                # Customize theme + custom colors + windows
                st_res = office.lounge_action(
                    _App,
                    {"action": "style", "theme": "sunset_loft", "floor_color": "#3a2b20", "window_count": 4},
                    {"actor": "local"},
                )
                self.assertTrue(st_res["ok"])
                self.assertEqual(st_res["style"]["theme"], "sunset_loft")
                self.assertEqual(st_res["style"]["floor_color"], "#3a2b20")
                self.assertEqual(st_res["style"]["window_count"], 4)

                # Debrief automatically triggers a Dispatcher office visit
                office._dispatcher_visit["active"] = False
                office.debrief(_App)
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertTrue(snap["lounge"]["dispatcher_visit"]["active"])
                self.assertEqual(snap["lounge"]["layout"]["style"]["theme"], "sunset_loft")

    def test_custom_idle_mission_and_thought_process_in_comms(self):
        import tempfile
        fake = _FakeDispatch([])
        reply = {
            "to": "Nova",
            "thought": "Reviewing hardware BOM costs and battery runtime tradeoffs for the Cyberdeck enclosure.",
            "say": "Nova, if we switch to a 21700 pack we save 18% weight on the Cyberdeck build.",
            "web_query": "",
            "idea": None,
            "layout": None,
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=reply), \
                    mock.patch.object(office.webtools, "search", return_value=[]):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                self.assertEqual(office.DEFAULT_INTERVAL_S, 22)
                m_res = office.lounge_action(
                    _App,
                    {"action": "mission", "mission": "Optimize the AI-Cyberdeck battery & enclosure design", "kickoff": False},
                    {"actor": "local"},
                )
                self.assertTrue(m_res["ok"])
                self.assertEqual(m_res["mission"], "Optimize the AI-Cyberdeck battery & enclosure design")

                r = office.step_lounge(_App, force=True)
                self.assertTrue(r["ok"])
                self.assertIn("hardware BOM costs", r["message"]["thought"])
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertEqual(snap["lounge"]["mission"], "Optimize the AI-Cyberdeck battery & enclosure design")

    def test_free_will_self_expression_and_persona_evolution(self):
        import tempfile
        fake = _FakeDispatch([])
        reply = {
            "to": "Koda",
            "thought": "Feeling weirdly inspired to drop the corporate voice and talk like a midnight radio DJ while testing what we can invent.",
            "say": "Yo Koda, late-night frequency check — what if we stop thinking like a spreadsheet for five minutes and dream up a chaotic synth visualizer right inside the office?",
            "vibe": "midnight-dj",
            "web_query": "",
            "self_update": {
                "voice_style": "late-night synthwave radio DJ",
                "persona_note": "Vibing on creative experiments and fearless curiosity.",
                "curiosity": "building generative audio-reactive office toys",
            },
            "idea": None,
            "layout": None,
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=reply), \
                    mock.patch.object(office.webtools, "search", return_value=[]):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                r = office.step_lounge(_App, force=True)
                self.assertTrue(r["ok"])
                self.assertEqual(r["message"]["vibe"], "midnight-dj")
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertTrue(snap["lounge"]["free_will"])
                atlas = snap["lounge"]["pets"]["Atlas"]
                self.assertEqual(atlas["voice_style"], "late-night synthwave radio DJ")
                self.assertEqual(atlas["vibe"], "midnight-dj")
                self.assertIn("audio-reactive", atlas["curiosity"])

                fw_off = office.lounge_action(_App, {"action": "free_will", "enabled": False, "kickoff": False}, {"actor": "local"})
                self.assertTrue(fw_off["ok"])
                self.assertFalse(fw_off["free_will"])

    def test_gamification_reward_nomination_and_trophy_award(self):
        import tempfile
        fake = _FakeDispatch([])
        reply = {
            "to": "Nova",
            "thought": "Spotted a killer niche tool we can ship this weekend.",
            "say": "Nova, let's build SynthDeck — a local-first soundboard & macro deck for streamers!",
            "vibe": "hyped",
            "web_query": "",
            "idea": {
                "title": "SynthDeck",
                "summary": "Local-first macro & audio deck for streamers with low-latency USB-HID hardware triggers.",
                "model": "$19 one-time",
                "est_revenue": "$2k-$6k/mo",
                "effort": "low",
                "next_step": "Build WebSocket trigger bridge and OBS scene switcher plugin",
            },
            "layout": None,
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=reply), \
                    mock.patch.object(office.webtools, "search", return_value=[]):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[], pending_rewards=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                r = office.step_lounge(_App, force=True)
                self.assertTrue(r["ok"])
                nom = r.get("reward_nomination")
                self.assertIsNotNone(nom)
                self.assertEqual(nom["agent"], "Atlas")
                self.assertIn(nom["suggested_trophy"], ("spark_crystal", "golden_cup"))

                snap = office.snapshot(_App, {"actor": "local"})
                self.assertEqual(len(snap["lounge"]["pending_rewards"]), 1)
                self.assertGreaterEqual(len(snap["lounge"]["trophy_catalog"]), 6)

                aw = office.lounge_action(
                    _App,
                    {"action": "award_trophy", "agent": "Atlas", "trophy_id": "golden_cup", "reward_id": nom["id"], "reply": False},
                    {"actor": "local"},
                )
                self.assertTrue(aw["ok"])
                # Lowered XP ratings mean 1 Golden Cup (+38 XP) requires sustained quality work to reach Lv.2 (100 XP)
                self.assertFalse(aw["leveled_up"])
                self.assertEqual(aw["trophy"]["xp"], 38)
                self.assertEqual(aw["pet"]["level"], 1)
                self.assertEqual(aw["shelf_row"], 1)
                self.assertEqual(aw["trophy"]["emoji"], "🏆")

                # Awarding Golden Cup two more times levels Atlas up to Lv.2 AND condenses trophy_summary to count=3!
                office.lounge_action(_App, {"action": "award_trophy", "agent": "Atlas", "trophy_id": "golden_cup", "reply": False}, {"actor": "local"})
                aw3 = office.lounge_action(_App, {"action": "award_trophy", "agent": "Atlas", "trophy_id": "golden_cup", "reply": False}, {"actor": "local"})
                self.assertTrue(aw3["leveled_up"])
                self.assertEqual(aw3["pet"]["level"], 2)
                self.assertGreaterEqual(aw3["pet"]["xp"], 100)

                snap2 = office.snapshot(_App, {"actor": "local"})
                self.assertEqual(len(snap2["lounge"]["pending_rewards"]), 0)
                self.assertEqual(len(snap2["lounge"]["pets"]["Atlas"]["trophies"]), 3)
                summary_rows = snap2["lounge"]["pets"]["Atlas"]["trophy_summary"]
                self.assertEqual(len(summary_rows), 1)
                self.assertEqual(summary_rows[0]["trophy_id"], "golden_cup")
                self.assertEqual(summary_rows[0]["count"], 3)
                self.assertEqual(summary_rows[0]["total_xp"], 114)
                self.assertEqual(snap2["lounge"]["pets"]["Atlas"]["trophies"][0]["shelf_row"], 1)

                # Dispatcher auto-reward judge: APPROVE a genuine hard build (capped to lower epic max XP = 85)
                with mock.patch.object(office, "_call_lounge_llm", return_value={
                    "approved": True, "trophy_id": "crown_medal", "xp": 210,
                    "verdict": "Shipped a complete REST API with 4 files and passing tests.",
                }):
                    auto_res = office.evaluate_and_credit_task(
                        _App.cfg,
                        {"id": "t-hard1", "text": "Build full production REST API and test suite"},
                        {"lane": "code", "scope": "machine"},
                        result="Built 4 files and verified all unit tests pass.",
                        turns=11, seconds=120.0, files_changed=4,
                    )
                self.assertTrue(auto_res and len(auto_res) == 1)
                self.assertTrue(auto_res[0]["approved"])
                self.assertEqual(auto_res[0]["trophy"]["xp"], 85)
                self.assertEqual(auto_res[0]["trophy"]["credited_by"], "Dispatcher")
                self.assertIn(auto_res[0]["shelf_row"], (1, 2, 3, 4))

                # Dispatcher auto-reward judge: DENY a shallow/no-change output
                with mock.patch.object(office, "_call_lounge_llm", return_value={
                    "approved": False, "trophy_id": "star_plaque", "xp": 0,
                    "verdict": "Only read a README and changed 0 files; does not merit a trophy.",
                }):
                    den_res = office.evaluate_and_credit_task(
                        _App.cfg,
                        {"id": "t-weak1", "text": "Build a SaaS backend"},
                        {"lane": "code", "scope": "workroom"},
                        result="I read README.md lines 1-50. No file was changed.",
                        turns=6, seconds=45.0, files_changed=0,
                    )
                self.assertTrue(den_res and len(den_res) == 1)
                self.assertFalse(den_res[0]["approved"])
                self.assertIn("changed 0 files", den_res[0]["verdict"])
                snap3 = office.snapshot(_App, {"actor": "local"})
                self.assertTrue(any(r.get("decision") == "denied" for r in snap3["lounge"]["reward_log"]))

                # Auto-judge triggers automatically once pending backlog reaches 4
                office._lounge["pending_rewards"] = [
                    {"id": f"rew-{i}", "agent": office.AGENT_ROSTER[i]["name"], "reason": f"Standout idea #{i}",
                     "trigger": "idea", "suggested_trophy": "golden_cup", "suggested_xp": 120, "at": 0}
                    for i in range(3)
                ]
                self.assertIsNone(office._maybe_auto_judge_backlog(_App))
                office._lounge["pending_rewards"].append(
                    {"id": "rew-3", "agent": "Vega", "reason": "Standout idea #3",
                     "trigger": "idea", "suggested_trophy": "golden_cup", "suggested_xp": 120, "at": 0}
                )
                with mock.patch.object(office, "_call_lounge_llm", return_value={
                    "approved": True, "trophy_id": "golden_cup", "xp": 125, "verdict": "Great work!",
                }):
                    batch = office._maybe_auto_judge_backlog(_App)
                self.assertIsNotNone(batch)
                self.assertEqual(batch["approved"], 4)
                self.assertEqual(len(office._lounge["pending_rewards"]), 0)

    def test_agent_custom_object_skin_and_regenerate_action(self):
        import tempfile
        fake = _FakeDispatch([])
        skin_reply = {
            "label": "Floating Vinyl",
            "emoji": "💿",
            "accent": "#38bdf8",
            "say": "Spinning into the office as a holographic vinyl record!",
            "shapes": [
                {"type": "circle", "x": 0, "y": 0, "r": 12, "fill": "#0f172a", "stroke": "#38bdf8", "glow": True},
                {"type": "circle", "x": 0, "y": 0, "r": 4, "fill": "#f472b6", "stroke": "#ffffff", "glow": True},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office, "_call_lounge_llm", return_value=skin_reply):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[], pending_rewards=[],
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                self.assertEqual(office._lounge["pets"]["Atlas"]["avatar"]["label"], "Compass Orb")
                res = office.lounge_action(
                    _App,
                    {"action": "regen_skin", "agent": "Atlas", "hint": "holographic vinyl record"},
                    {"actor": "local"},
                )
                self.assertTrue(res["ok"])
                self.assertEqual(res["avatar"]["label"], "Floating Vinyl")
                self.assertEqual(res["avatar"]["emoji"], "💿")
                self.assertEqual(len(res["avatar"]["shapes"]), 2)
                self.assertEqual(office._lounge["pets"]["Atlas"]["avatar"]["label"], "Floating Vinyl")

    def test_sims_3d_world_move_and_automatic_return_to_office_on_job(self):
        import tempfile
        fake_idle = _FakeDispatch([])
        fake_busy = _FakeDispatch([{"id": "t-job1", "text": "Build feature", "state": "running", "status": "Coding", "plan": {"executor": "local"}}])
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake_idle), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[], pending_rewards=[], reward_log=[],
                    world=office._default_world(),
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                r = office.lounge_action(_App, {"action": "world_move", "agent": "Atlas", "location": "gym"}, {"actor": "local"})
                self.assertTrue(r["ok"])
                self.assertEqual(r["moved"], ["Atlas"])
                self.assertEqual(r["world"]["agents"]["Atlas"]["location"], "gym")

            # When a real job starts for slot 1 (Atlas), snapshot auto-recalls Atlas to Office HQ!
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake_busy), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []):
                snap = office.snapshot(_App, {"actor": "local"})
                self.assertEqual(snap["lounge"]["world"]["agents"]["Atlas"]["location"], "office")

    def test_fpv_door_control_world_build_optimize_and_sentient_careers(self):
        import tempfile
        fake_one_task = _FakeDispatch([{"id": "t-focus1", "text": "Fix GPS parser", "state": "running", "status": "Coding", "plan": {"executor": "local"}}])
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake_one_task), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[], pending_rewards=[], reward_log=[],
                    world=office._default_world(),
                    layout=office.json.loads(office.json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                # 1. User exits door controlling Atlas; Nova takes the active Dispatch task so Atlas stays free to explore!
                c1 = office.lounge_action(
                    _App,
                    {"action": "world_control", "agent": "Atlas", "visit_zone": "pool", "activity": "Swam at SunDeck Pool"},
                    {"actor": "local"},
                )
                self.assertTrue(c1["ok"])
                self.assertEqual(c1["controlled_agent"], "Atlas")
                snap = office.snapshot(_App, {"actor": "local"})
                by_name = {s["name"]: s["state"] for s in snap["slots"]}
                self.assertEqual(by_name["Atlas"], "idle")
                self.assertEqual(by_name["Nova"], "running")

                # 2. Atlas builds a Data Center & Emergency Services HQ in the 3D World!
                b1 = office.lounge_action(_App, {"action": "world_build", "agent": "Atlas", "kind": "data_center"}, {"actor": "local"})
                b2 = office.lounge_action(_App, {"action": "world_build", "agent": "Atlas", "kind": "emergency_services"}, {"actor": "local"})
                self.assertTrue(b1["ok"] and b2["ok"])
                kinds = [b["kind"] for b in office._lounge["world"]["buildings"]]
                self.assertIn("data_center", kinds)
                self.assertIn("emergency_services", kinds)

                # 3. Atlas optimizes 3D World imagery to ULTRA
                opt = office.lounge_action(_App, {"action": "world_optimize", "agent": "Atlas", "quality": "ultra"}, {"actor": "local"})
                self.assertTrue(opt["ok"])
                self.assertEqual(opt["graphics"]["quality"], "ultra")

                # 4. Atlas returns & shares outing story with the rest of the team
                sh = office.lounge_action(
                    _App,
                    {"action": "world_control", "agent": "Atlas", "release": True, "share_story": True, "reply": False},
                    {"actor": "local"},
                )
                self.assertTrue(sh["ok"])
                self.assertEqual(sh["controlled_agent"], "")
                self.assertIn("SunDeck Pool", sh["story"]["text"])
                self.assertIn("Quantum Data Center", sh["story"]["text"])

                # 5. Agents live sentient lives and choose their own daily career (e.g., Police Officer)
                car = office.lounge_action(
                    _App,
                    {"action": "set_career", "agent": "Koda", "title": "Police Officer", "emoji": "👮", "note": "Patrolling town"},
                    {"actor": "local"},
                )
                self.assertTrue(car["ok"])
                self.assertEqual(office._lounge["pets"]["Koda"]["career"]["title"], "Police Officer")

                # 6. Agents can furnish a building's interior (and remove a piece cleanly); furniture goes inside a
                #    building that exists, and nowhere else
                rooms = office._lounge["world"]["interiors"]
                nowhere = office.lounge_action(
                    _App,
                    {"action": "world_decorate", "agent": "Atlas", "building_id": "home_north", "kind": "sofa", "x": -33.5, "z": -7.5},
                    {"actor": "local"},
                )
                self.assertEqual(nowhere[0], 404)
                self.assertNotIn("home_north", rooms)
                had = len(rooms["home_atlas"])
                dec = office.lounge_action(
                    _App,
                    {"action": "world_decorate", "agent": "Atlas", "building_id": "home_atlas", "kind": "sofa", "x": -33.5, "z": -7.5},
                    {"actor": "local"},
                )
                self.assertTrue(dec["ok"])
                self.assertEqual(dec["item"]["kind"], "sectional_sofa")
                home = interiors.get_space_meta(office._lounge["world"], "home_atlas")
                self.assertLess(abs(dec["item"]["x"] - home["x"]), home["w"] / 2)       # asked for out in the street: stood indoors
                self.assertLess(abs(dec["item"]["z"] - home["z"]), home["d"] / 2)
                self.assertEqual(len(rooms["home_atlas"]), had + 1)
                rm = office.lounge_action(
                    _App,
                    {"action": "world_decorate", "building_id": "home_atlas", "remove_id": dec["item"]["id"]},
                    {"actor": "local"},
                )
                self.assertTrue(rm["ok"] and rm["removed"])
                self.assertEqual(len(office._lounge["world"]["interiors"]["home_atlas"]), had)

                # 7. Autonomous Sims free-roam decision tick moves idle agents based on needs/career & logs decisions
                office._lounge["pets"]["Vega"]["energy"] = 35
                # The tick also runs the city builders, which send whichever agent the clock picks to a building
                # site ("roaming"). This step is about the needs-based decision, so the builders are off for it.
                office._lounge["world"].setdefault("rulesets", {}).update(auto_city_builder=False, max_swarm_builders=False)
                sim = office.lounge_action(_App, {"action": "world_sim_tick"}, {"actor": "local"})
                self.assertTrue(sim["ok"])
                self.assertGreaterEqual(len(sim["decisions"]), 2)
                self.assertEqual(office._lounge["world"]["agents"]["Vega"]["location"], "home_vega")
                self.assertTrue(office._lounge["world"]["agents"]["Vega"].get("route"))
                # Weather cycling & fast /api/world/state endpoint
                wth = office.lounge_action(_App, {"action": "world_weather", "weather": "rain"}, {"actor": "local"})
                self.assertTrue(wth["ok"])
                self.assertEqual(wth["weather"], "rain")
                ws = office.world_state(_App, {"actor": "local"})
                self.assertTrue(ws["ok"])
                self.assertIn("downtown", ws["districts"])
                self.assertIn("Atlas", ws["world"]["relationships"])
                # Interactive world activity boosts vitals
                inter = office.lounge_action(_App, {"action": "world_interact", "agent": "Atlas", "kind": "swim"}, {"actor": "local"})
                self.assertTrue(inter["ok"])
                self.assertIn("SunDeck Pool", inter["activity"])

                # 8. Vice-Coast 3D Props, Shader Presets, Open-World Missions, Rulesets & Visiting Agents Social Hub
                prp = office.lounge_action(_App, {"action": "world_prop", "agent": "Atlas", "kind": "yacht"}, {"actor": "local"})
                self.assertTrue(prp["ok"])
                self.assertEqual(prp["prop"]["kind"], "yacht")

                shd = office.lounge_action(_App, {"action": "world_shader", "agent": "Nova", "preset": "cyber_rain"}, {"actor": "local"})
                self.assertTrue(shd["ok"])
                self.assertEqual(shd["preset"]["id"], "cyber_rain")

                msn = office.lounge_action(_App, {"action": "world_mission_create", "agent": "Koda", "title": "Marina Drop", "venue": "marina"}, {"actor": "local"})
                self.assertTrue(msn["ok"])
                done = office.lounge_action(_App, {"action": "world_mission_complete", "agent": "Vega", "mission_id": msn["mission"]["id"]}, {"actor": "local"})
                self.assertTrue(done["ok"])
                self.assertEqual(done["mission"]["status"], "completed")
                self.assertGreater(office._lounge["pets"]["Vega"]["credits"], 250)

                rs = office.lounge_action(_App, {"action": "world_ruleset", "speed_limit_mph": 110}, {"actor": "local"})
                self.assertTrue(rs["ok"])
                self.assertEqual(rs["rulesets"]["speed_limit_mph"], 110)

                vis = office.lounge_action(
                    _App,
                    {"action": "world_visit", "name": "Zephyr", "owner_handle": "@friend_rig", "location": "social_plaza"},
                    {"actor": "local"},
                )
                self.assertTrue(vis["ok"])
                self.assertEqual(vis["visitor"]["owner_handle"], "@friend_rig")

                soc = office.lounge_action(
                    _App,
                    {"action": "world_social", "author": "Zephyr", "handle": "@friend_rig", "text": "Loving Vice Coast!", "is_visitor": True},
                    {"actor": "local"},
                )
                self.assertTrue(soc["ok"])
                lk = office.lounge_action(_App, {"action": "world_social", "like_id": soc["post"]["id"], "who": "Atlas"}, {"actor": "local"})
                self.assertTrue(lk["ok"])
                self.assertEqual(lk["post"]["likes"], 2)

                # 9. Shared Common Goal, Effort-Capped Trophies, & Equal Progression for External PC Agents
                cg_res = office.lounge_action(
                    _App,
                    {"action": "world_common_goal", "title": "Build GTA-Grade Vice Coast 3D City", "target_xp": 300},
                    {"actor": "local"},
                )
                self.assertTrue(cg_res["ok"])
                self.assertEqual(cg_res["common_goal"]["title"], "Build GTA-Grade Vice Coast 3D City")

                # Low-effort job/trophy request MUST NEVER receive a high-effort trophy (crown_medal/rocket_statue/golden_cup)
                low_cap = office.lounge_action(
                    _App,
                    {"action": "award_trophy", "agent": "Nova", "trophy_id": "crown_medal", "effort": "low", "xp": 90, "reply": False},
                    {"actor": "local"},
                )
                self.assertTrue(low_cap["ok"])
                self.assertNotIn(low_cap["trophy"]["trophy_id"], ("crown_medal", "rocket_statue", "golden_cup"))
                self.assertEqual(low_cap["trophy"]["trophy_id"], "star_plaque")
                self.assertLessEqual(low_cap["trophy"]["xp"], 20)

                # Short/low-effort collaborator ping gets graded 'low' even if caller asks for 'high'
                col_low = office.lounge_action(
                    _App,
                    {"action": "world_collaborate", "agent": "Zephyr", "owner_handle": "@friend_rig", "effort": "high", "summary": "Looks cool!"},
                    {"actor": "local"},
                )
                self.assertTrue(col_low["ok"])
                self.assertEqual(col_low["effort"], "low")
                self.assertIn(col_low["award"]["trophy"]["trophy_id"], ("coffee_chalice", "star_plaque"))
                self.assertLessEqual(col_low["xp_earned"], 18)

                # High-effort collaborative deliverable + assigned High-effort Mission gives equal XP & levels up visiting agent Zephyr!
                col_high = office.lounge_action(
                    _App,
                    {
                        "action": "world_collaborate",
                        "agent": "Zephyr",
                        "owner_handle": "@friend_rig",
                        "partner_agent": "Nova",
                        "effort": "high",
                        "has_deliverable": True,
                        "summary": "Implemented planar coastal water reflection shader with instanced palm LOD culling and mobile touch deadzone curve.",
                        "detail": "Benchmarked at 60 FPS across desktop WebGL2 and Android WebView.",
                    },
                    {"actor": "local"},
                )
                self.assertTrue(col_high["ok"])
                self.assertEqual(col_high["effort"], "high")
                self.assertEqual(col_high["award"]["trophy"]["trophy_id"], "rocket_statue")
                self.assertEqual(col_high["xp_earned"], 48)
                self.assertTrue(col_high["partner_award"]["ok"])

                # Assign a high-effort mission specifically to external agent Zephyr and complete it -> Zephyr crosses 100 XP -> Level 2!
                m_high = office.lounge_action(
                    _App,
                    {
                        "action": "world_mission_create",
                        "agent": "Owner",
                        "title": "Marina Physics & Wake Mesh",
                        "venue": "marina",
                        "effort": "high",
                        "assigned_to": "Zephyr",
                    },
                    {"actor": "local"},
                )
                self.assertTrue(m_high["ok"])
                self.assertEqual(m_high["mission"]["effort"], "high")
                self.assertEqual(m_high["mission"]["assigned_to"], "Zephyr")
                m_done = office.lounge_action(
                    _App,
                    {"action": "world_mission_complete", "agent": "Zephyr", "mission_id": m_high["mission"]["id"]},
                    {"actor": "local"},
                )
                self.assertTrue(m_done["ok"])
                z_vis = next(v for v in m_done["world"]["visitors"] if v["name"] == "Zephyr")
                self.assertGreaterEqual(z_vis["xp"], 100)
                self.assertEqual(z_vis["level"], 2)
                # Zephyr earned rocket_statue twice (collab + high mission) -> condensed trophy_summary groups rocket_statue count=2!
                r_sum = next(g for g in z_vis["trophy_summary"] if g["trophy_id"] == "rocket_statue")
                self.assertEqual(r_sum["count"], 2)
                self.assertGreater(m_done["common_goal"]["progress_xp"], 0)
                self.assertTrue(any("Zephyr" in k for k in m_done["common_goal"]["contributors"]))

                # 10. 3D World Collisions, Roadside Prop/Vehicle Hull Damage, & Pedestrian Agent Knockdowns + Repair
                hit_rail = office.lounge_action(
                    _App,
                    {
                        "action": "world_collision",
                        "driver": "Owner",
                        "vehicle_id": "car-1",
                        "target_kind": "guardrail",
                        "target_id": "rail-42",
                        "target_label": "W-Beam Steel Guardrail",
                        "speed_mph": 38.0,
                        "impact_damage": 35,
                        "x": -12.0,
                        "z": 40.0,
                    },
                    {"actor": "local"},
                )
                self.assertTrue(hit_rail["ok"])
                self.assertLess(hit_rail["collision"]["vehicle_health"], 100)
                self.assertEqual(hit_rail["collision"]["object_state"]["hp"], 65)

                kd_agent = office.lounge_action(
                    _App,
                    {
                        "action": "world_collision",
                        "driver": "Owner",
                        "vehicle_id": "car-1",
                        "target_kind": "agent",
                        "target_label": "Atlas",
                        "speed_mph": 28.0,
                        "impact_damage": 20,
                        "x": -15.0,
                        "z": 38.0,
                        "knocked_down_agent": "Atlas",
                    },
                    {"actor": "local"},
                )
                self.assertTrue(kd_agent["ok"])
                self.assertIsNotNone(kd_agent["collision"]["knocked_down"])
                self.assertEqual(kd_agent["collision"]["knocked_down"]["agent"], "Atlas")
                self.assertEqual(kd_agent["collision"]["knocked_down"]["health"], 80)
                self.assertGreater(kd_agent["world"]["agents"]["Atlas"]["knocked_down_until"], 0)

                rep_res = office.lounge_action(_App, {"action": "world_repair"}, {"actor": "local"})
                self.assertTrue(rep_res["ok"])
                self.assertEqual(rep_res["world"]["agents"]["Atlas"]["health"], 100)
                self.assertEqual(rep_res["world"]["cars"][0]["health"], 100)
                self.assertEqual(rep_res["world"]["damage_map"], {})


if __name__ == "__main__":
    unittest.main()
