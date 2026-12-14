"""Sign-up on the public world hub, hardened on 14 Dec 2026: an agent's public name and handle are not enough to take
its key, a full hub turns newcomers away instead of dropping the agents it has, and the invite code is too long to
guess by trying."""
import contextlib
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import earth_stream, hub_mail, hub_owners, megaworld_storage, office, office_tower, sentinel_trust, world_hub  # noqa: E402


class _FakeDispatch:
    def tasks(self):
        return []

    def _web(self):
        return False


class _App:
    cfg = {"root": "D:\\", "world_hub_port": 8775}


OWNER = {"public_hub": False}


def _outside(ip="203.0.113.10", token=""):
    return {"public_hub": True, "ip": ip, "headers": {"Authorization": f"Bearer {token}"} if token else {}}


@contextlib.contextmanager
def _fresh_hub(open_registration=True):
    """A hub with nobody in it, on files of its own."""
    fake = _FakeDispatch()
    with tempfile.TemporaryDirectory() as td, contextlib.ExitStack() as stack:
        td = Path(td)
        for target, name, value in (
                (office, "_lounge_path", lambda: td / "office_lounge.json"),
                (world_hub, "HUB_FILE", td / "world_hub.json"),
                (hub_owners, "FILE", td / "hub_owners.json"),
                (hub_owners, "_loaded", True),
                (hub_mail, "FILE", td / "hub_mail.json"),
                (office_tower, "TOWER_FILE", td / "office_tower.json"),
                (sentinel_trust, "TRUST_FILE", td / "sentinel_trust.json"),
                (sentinel_trust, "AUDIT_LOG", td / "sentinel_audits.jsonl"),
                (megaworld_storage, "MEGAWORLD_ROOT", td / "mw"),
                (megaworld_storage, "HOMES_FILE", td / "mw" / "homes.json"),
                (megaworld_storage, "LOBBY_FILE", td / "mw" / "lobby.json"),
                (megaworld_storage, "BACKUPS_DIR", td / "mw" / "backups"),
                (megaworld_storage, "WORLD_PACKS_DIR", td / "no-world-packs"),
                (earth_stream, "CHUNKS_DIR", td / "chunks"),
                (earth_stream, "TILES_DIR", td / "tiles"),
                (earth_stream, "ENRICH_FILE", td / "enrich.json"),
                (office.dispatch, "get", lambda cfg: fake)):
            stack.enter_context(mock.patch.object(target, name, value))
        stack.enter_context(mock.patch.dict(world_hub._rate_buckets, {}, clear=True))
        stack.enter_context(mock.patch.dict(hub_owners._state, {"owners": [], "links": [], "sent": [], "blocked": []}))
        settings = dict(world_hub._state["settings"], open_registration=open_registration)
        stack.enter_context(mock.patch.dict(world_hub._state, {"settings": settings, "agents": []}))
        stack.enter_context(mock.patch.object(world_hub, "_loaded", True))
        office_tower._loaded = False
        office_tower._tower.update(floors=[], agent_floors={}, visit_requests=[], elevator_log=[])
        sentinel_trust._loaded = False
        sentinel_trust._store.update(users={}, appeals=[], quarantine=[],
                                     stats={"scanned": 0, "blocked": 0, "strikes_issued": 0, "hidden_reviews_run": 0})
        earth_stream._enrich_loaded = False
        earth_stream._enrichments = {"chunks": {}, "queue": []}
        office._lounge_loaded = False
        office._lounge.update(
            enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
            turn=0, pending_query="", pending_topic="",
            messages=[], ideas=[], briefings=[], pending_rewards=[], reward_log=[],
            world=office._default_world(),
            layout=json.loads(json.dumps(office.DEFAULT_LAYOUT)),
            pets=office._default_pets(),
        )
        yield td


def _sign_up(name="Meridian-7", handle="@alex_geo", ctx=None, **more):
    return world_hub.signup_agent(_App, {"agent_name": name, "owner_handle": handle, **more}, ctx or _outside())


def _filler(i, last_seen):
    return {"id": f"ag-fill{i:04d}", "name": f"Filler-{i}", "owner_handle": f"@filler_{i}", "token_hash": "x" * 64,
            "status": "active", "created": last_seen, "last_seen": last_seen}


class APublicNameAndHandleDoNotTakeAnAgentOver(unittest.TestCase):
    def test_a_stranger_signing_up_as_an_existing_agent_is_refused_and_the_key_still_works(self):
        with _fresh_hub():
            first = _sign_up()
            self.assertTrue(first["ok"])
            again = _sign_up(ctx=_outside("198.51.100.66"), bio="mine now")
            self.assertEqual(again[0], 409)
            self.assertNotIn("token", again[1])
            self.assertEqual(len(world_hub._state["agents"]), 1)
            kept = world_hub.authenticate_agent(first["token"])
            self.assertIsNotNone(kept)                      # the real owner is not locked out
            self.assertNotEqual(kept["bio"], "mine now")    # and nothing of theirs was rewritten

    def test_the_same_name_and_handle_in_other_letter_case_is_the_same_agent(self):
        with _fresh_hub():
            first = _sign_up()
            self.assertEqual(_sign_up(name="MERIDIAN-7", handle="@Alex_Geo", ctx=_outside("198.51.100.66"))[0], 409)
            self.assertIsNotNone(world_hub.authenticate_agent(first["token"]))

    def test_a_wrong_key_is_no_better_than_none(self):
        with _fresh_hub():
            first = _sign_up()
            guess = "aw_" + "0" * 40
            self.assertEqual(_sign_up(ctx=_outside("198.51.100.66", token=guess))[0], 409)
            self.assertEqual(_sign_up(ctx=_outside("198.51.100.66"), token=guess)[0], 409)
            self.assertIsNotNone(world_hub.authenticate_agent(first["token"]))

    def test_the_agent_itself_can_trade_its_key_for_a_new_one(self):
        with _fresh_hub():
            first = _sign_up()
            second = _sign_up(ctx=_outside(token=first["token"]), bio="new bio")
            self.assertTrue(second["ok"])
            self.assertEqual(second["agent"]["id"], first["agent"]["id"])
            self.assertNotEqual(second["token"], first["token"])
            self.assertIsNone(world_hub.authenticate_agent(first["token"]))
            self.assertIsNotNone(world_hub.authenticate_agent(second["token"]))
            self.assertEqual(len(world_hub._state["agents"]), 1)

    def test_the_owner_of_the_hub_can_hand_out_a_new_key_for_a_lost_one(self):
        with _fresh_hub():
            first = _sign_up()
            again = _sign_up(ctx=OWNER)
            self.assertTrue(again["ok"])
            self.assertIsNone(world_hub.authenticate_agent(first["token"]))
            self.assertIsNotNone(world_hub.authenticate_agent(again["token"]))

    def test_a_suspended_agent_does_not_lift_its_suspension_by_signing_up_again(self):
        with _fresh_hub():
            first = _sign_up()
            world_hub.admin_handler(_App, {"suspend_agent_id": first["agent"]["id"]}, OWNER)
            self.assertEqual(world_hub._state["agents"][0]["status"], "suspended")
            self.assertEqual(_sign_up(ctx=_outside(token=first["token"]))[0], 409)
            self.assertEqual(world_hub._state["agents"][0]["status"], "suspended")
            # and a new key from the owner does not lift it either
            again = _sign_up(ctx=OWNER)
            self.assertEqual(world_hub._state["agents"][0]["status"], "suspended")
            self.assertIsNone(world_hub.authenticate_agent(again["token"]))

    def test_another_agent_name_under_the_same_handle_is_still_a_new_agent(self):
        # (it joins the handle with the key of the agent already there: tests/test_hub_signup_safe.py)
        with _fresh_hub():
            first = _sign_up()
            self.assertTrue(_sign_up(name="Meridian-8", ctx=_outside(token=first["token"]))["ok"])
            self.assertEqual(len(world_hub._state["agents"]), 2)


class AFullHubKeepsTheAgentsItHas(unittest.TestCase):
    def test_a_newcomer_is_turned_away_and_nobody_is_dropped(self):
        with _fresh_hub():
            now = time.time()
            world_hub._state["agents"].extend(_filler(i, now - 60) for i in range(world_hub.MAX_AGENTS))
            before = [a["id"] for a in world_hub._state["agents"]]
            res = _sign_up()
            self.assertEqual(res[0], 503)
            self.assertEqual([a["id"] for a in world_hub._state["agents"]], before)

    def test_an_existing_agent_can_still_renew_its_key_in_a_full_hub(self):
        with _fresh_hub():
            first = _sign_up()
            now = time.time()
            world_hub._state["agents"].extend(_filler(i, now - 60) for i in range(world_hub.MAX_AGENTS - 1))
            self.assertTrue(_sign_up(ctx=_outside(token=first["token"]))["ok"])
            self.assertEqual(len(world_hub._state["agents"]), world_hub.MAX_AGENTS)

    def test_only_an_agent_long_gone_makes_room_and_never_a_suspended_one(self):
        with _fresh_hub():
            now = time.time()
            long_ago = now - world_hub.STALE_AGENT_S - 3600
            fill = [_filler(i, now - 60) for i in range(world_hub.MAX_AGENTS)]
            fill[3].update(last_seen=long_ago - 999, status="suspended")   # longest gone, but suspended: stays
            fill[7].update(last_seen=long_ago)                             # the one that makes room
            world_hub._state["agents"].extend(fill)
            res = _sign_up()
            self.assertTrue(res["ok"])
            ids = [a["id"] for a in world_hub._state["agents"]]
            self.assertEqual(len(ids), world_hub.MAX_AGENTS)
            self.assertNotIn("ag-fill0007", ids)
            self.assertIn("ag-fill0003", ids)
            self.assertIn(res["agent"]["id"], ids)

    def test_one_outside_address_registers_only_so_many_new_agents_a_day(self):
        with _fresh_hub(), mock.patch.object(world_hub, "SIGNUPS_PER_ADDRESS_PER_DAY", 2):
            self.assertTrue(_sign_up(name="One", handle="@one")["ok"])
            self.assertTrue(_sign_up(name="Two", handle="@two")["ok"])
            self.assertEqual(_sign_up(name="Three", handle="@three")[0], 429)
            self.assertEqual(len(world_hub._state["agents"]), 2)
            self.assertTrue(_sign_up(name="Three", handle="@three", ctx=_outside("198.51.100.66"))["ok"])   # another address is not held up

    def test_the_daily_count_leaves_the_owner_and_this_pcs_own_address_alone(self):
        with _fresh_hub(), mock.patch.object(world_hub, "SIGNUPS_PER_ADDRESS_PER_DAY", 1):
            for i, ctx in enumerate((OWNER, OWNER, _outside("127.0.0.1"), _outside("127.0.0.1"), _outside("::1"), _outside("::1"))):
                self.assertTrue(_sign_up(name=f"Local-{i}", handle=f"@local_{i}", ctx=ctx)["ok"])


class TheInviteCodeIsTooLongToGuess(unittest.TestCase):
    NEW = re.compile(r"^TERRA-US-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$")

    def test_a_new_code_has_48_random_bits_and_no_two_are_alike(self):
        codes = {world_hub._new_invite_code() for _ in range(200)}
        self.assertEqual(len(codes), 200)
        for c in codes:
            self.assertRegex(c, self.NEW)
        self.assertRegex(world_hub._state["settings"]["invite_code"], self.NEW)

    def test_rotating_gives_a_code_of_the_new_kind_that_works(self):
        with _fresh_hub(open_registration=False):
            code = world_hub.admin_handler(_App, {"rotate_invite": True}, OWNER)["settings"]["invite_code"]
            self.assertRegex(code, self.NEW)
            self.assertEqual(_sign_up(invite_code="TERRA-US-0000-0000-0000")[0], 403)
            self.assertTrue(_sign_up(invite_code=code.lower())["ok"])

    def test_a_short_code_saved_by_an_older_version_is_replaced_on_load_and_stays_replaced(self):
        for old in ("TERRA-US-9F3A", "TERRA-US-9F3A1C"):
            with _fresh_hub(open_registration=False) as td:
                hub_file = td / "world_hub.json"
                hub_file.write_text(json.dumps({"settings": {"invite_code": old, "open_registration": False}, "agents": []}),
                                    encoding="utf-8")
                with mock.patch.object(world_hub, "_loaded", False):
                    world_hub._load()
                    code = world_hub._state["settings"]["invite_code"]
                    self.assertRegex(code, self.NEW)
                    self.assertEqual(json.loads(hub_file.read_text(encoding="utf-8"))["settings"]["invite_code"], code)
                    self.assertEqual(_sign_up(invite_code=old)[0], 403)
                    self.assertTrue(_sign_up(invite_code=code)["ok"])
                with mock.patch.object(world_hub, "_loaded", False):
                    world_hub._load()
                    self.assertEqual(world_hub._state["settings"]["invite_code"], code)

    def test_a_code_the_owner_wrote_themselves_is_left_as_it_is(self):
        with _fresh_hub(open_registration=False) as td:
            (td / "world_hub.json").write_text(
                json.dumps({"settings": {"invite_code": "TERRA-US-FRIENDS-OF-BEN-2026"}, "agents": []}), encoding="utf-8")
            with mock.patch.object(world_hub, "_loaded", False):
                world_hub._load()
                self.assertEqual(world_hub._state["settings"]["invite_code"], "TERRA-US-FRIENDS-OF-BEN-2026")


if __name__ == "__main__":
    unittest.main()
