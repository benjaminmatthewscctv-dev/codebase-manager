"""The owner is paired by email (phase 2 of the Open Range brief).

An outside agent signs up with its owner's email address. It waits, able to do nothing, until the person at that
address opens the mailed link and confirms; they are then given an owner key of their own. The agent supplies the
address, so the limits on what the hub will mail are part of the feature. Tested here: the sender (cbm/hub_mail.py),
the store of owners, links and mail counts (cbm/hub_owners.py), sign-up and the pairing routes (cbm/world_hub.py),
and the page behind the link (web/world-pair.js). No test sends mail: the sender is a stand-in throughout."""
import contextlib
import json
import os
import re
import shutil
import smtplib
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log, and sends no mail
from cbm import audit, hub_mail, hub_owners, office, sentinel_trust, world_hub  # noqa: E402
from test_signup_hardening import OWNER, _App, _fresh_hub, _outside, _sign_up  # noqa: E402

EMAIL = "pat.owner@example.com"
T0 = 1_800_000_000.0
GOOD = {"host": "smtp.example.net", "port": 587, "user": "sender@example.net", "password": "app-pass-1234",
        "from": "range@example.net", "from_name": "Open Range"}


def _code(mail):
    """The code in the link of a mail the hub sent."""
    return re.search(r"/pair#([A-Za-z0-9_-]+)", mail["text"]).group(1)


@contextlib.contextmanager
def _hub_with_mail(send=None):
    """A fresh hub on which mail is set up. -> the list of mails it "sent"."""
    sent = []

    def record(to, subject, text, s=None):
        sent.append({"to": to, "subject": subject, "text": text})
        return True, ""

    with _fresh_hub(), mock.patch.object(hub_mail, "problem", lambda s=None: ""), \
            mock.patch.object(hub_mail, "send", send or record):
        yield sent


def _pair(code, action="confirm", ctx=None, **more):
    return world_hub.pair_handler(_App, {"code": code, "action": action, **more}, ctx or _outside("198.51.100.200"))


# ============================================================================================ the sender
class _FakeSMTP:
    """Stands in for smtplib.SMTP: remembers what was asked of it, in order."""
    made = []
    offers_starttls = True
    login_error = None
    refused = {}

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls, self.sent = [], []
        type(self).made.append(self)

    def ehlo(self):
        self.calls.append("ehlo")

    def has_extn(self, name):
        return self.offers_starttls and name == "starttls"

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append("login")
        self.signed_in = (user, password)
        if self.login_error:
            raise self.login_error

    def send_message(self, msg, from_addr=None, to_addrs=None):
        self.calls.append("send")
        self.sent.append((msg, from_addr, to_addrs))
        return dict(self.refused)

    def quit(self):
        self.calls.append("quit")

    def close(self):
        self.calls.append("close")


@contextlib.contextmanager
def _smtp(cls=_FakeSMTP, **attrs):
    fake = type("Fake", (cls,), dict(attrs, made=[]))
    with mock.patch.object(hub_mail.smtplib, "SMTP", fake), mock.patch.object(hub_mail.smtplib, "SMTP_SSL", fake):
        yield fake.made


class TheSender(unittest.TestCase):
    def test_only_one_plain_address_is_an_address(self):
        for good in ("pat@example.com", "Pat.Owner+range@mail.example.co.uk", "a_b%c-d@x-y.example"):
            self.assertEqual(hub_mail.clean_address(f"  {good} "), good)
        for bad in ("", "pat", "pat@example", "pat@@example.com", "pat owner@example.com", "pat@exa mple.com",
                    "Pat <pat@example.com>", "pat@example.com, eve@example.com", "pat@example.com;eve@example.com",
                    "pat@example.com\nBcc: eve@example.com", "pat@example.com\r\nSubject: hi", ".pat@example.com",
                    "pat.@example.com", "pa..t@example.com", "pat@-example.com", "pat@[10.0.0.1]", "pat@10.0.0.1",
                    "p" * 65 + "@example.com", "pat@" + "x" * 250 + ".com", None, 7):
            self.assertEqual(hub_mail.clean_address(bad), "", bad)

    def test_the_settings_come_from_a_file_under_data_or_the_environment(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(hub_mail, "FILE", Path(td) / "hub_mail.json"):
            self.assertFalse(hub_mail.is_set_up())                       # no file: mail is simply off
            self.assertIn("no mail server", hub_mail.problem())
            hub_mail.FILE.write_text(json.dumps(GOOD), encoding="utf-8")
            self.assertEqual(hub_mail.settings(), GOOD)
            self.assertTrue(hub_mail.is_set_up())
            with mock.patch.dict(os.environ, {"OPEN_RANGE_SMTP_PASSWORD": "from-env", "OPEN_RANGE_SMTP_PORT": "465"}):
                got = hub_mail.settings()
                self.assertEqual((got["password"], got["port"], got["host"]), ("from-env", 465, GOOD["host"]))
            hub_mail.FILE.write_text("not json", encoding="utf-8")
            self.assertFalse(hub_mail.is_set_up())
        self.assertEqual(hub_mail.FILE.parent.name, _audit_isolation._DIR.name)   # a run reads no real settings

    def test_incomplete_settings_are_said_in_words_and_never_with_the_password(self):
        for change, said in (({"host": ""}, "no mail server"), ({"host": "smtp example"}, "not a host name"),
                             ({"port": 0}, "port"), ({"from": ""}, "no sending address"),
                             ({"from": "Range <range@example.net>"}, "no sending address"),
                             ({"password": ""}, "half set"), ({"user": ""}, "half set"),
                             ({"from_name": "Open\nRange"}, "line break")):
            why = hub_mail.problem(dict(GOOD, **change))
            self.assertIn(said, why)
            self.assertNotIn(GOOD["password"], why)
        self.assertEqual(hub_mail.problem(dict(GOOD, user="", password="")), "")     # a relay that needs no sign-in

    def test_a_mail_goes_out_encrypted_signed_in_and_to_one_address(self):
        with _smtp() as made:
            ok, why = hub_mail.send("pat@example.com", "Confirm your\r\nagent", "Open the link.\n", dict(GOOD))
        self.assertEqual((ok, why), (True, ""))
        conn = made[0]
        self.assertEqual((conn.host, conn.port, conn.timeout), ("smtp.example.net", 587, hub_mail.TIMEOUT_S))
        self.assertEqual(conn.calls, ["ehlo", "starttls", "ehlo", "login", "send", "quit"])
        self.assertEqual(conn.signed_in, ("sender@example.net", "app-pass-1234"))
        msg, from_addr, to_addrs = conn.sent[0]
        self.assertEqual((from_addr, to_addrs), ("range@example.net", ["pat@example.com"]))
        self.assertEqual((msg["From"], msg["To"], msg["Subject"]),
                         ("Open Range <range@example.net>", "pat@example.com", "Confirm your agent"))
        self.assertEqual((msg["Auto-Submitted"], msg.get_content_type()), ("auto-generated", "text/plain"))
        self.assertTrue(msg["Message-ID"].endswith("@example.net>"))
        self.assertEqual(msg.get_content(), "Open the link.\n")
        self.assertIsNone(msg["Bcc"])
        self.assertIsNone(msg["Cc"])

    def test_port_465_is_encrypted_from_the_start_and_a_relay_is_not_signed_in_to(self):
        with _smtp() as made:
            self.assertTrue(hub_mail.send("pat@example.com", "s", "t", dict(GOOD, port=465, user="", password=""))[0])
        self.assertIsNotNone(made[0].context)
        self.assertEqual(made[0].calls, ["send", "quit"])

    def test_nothing_is_sent_to_a_server_that_offers_no_encryption(self):
        with _smtp(offers_starttls=False) as made:
            ok, why = hub_mail.send("pat@example.com", "s", "t", dict(GOOD))
        self.assertFalse(ok)
        self.assertEqual(made[0].calls, ["ehlo", "close"])               # no sign-in, no mail, in the clear

    def test_a_failure_is_an_answer_not_an_error_and_never_names_the_password(self):
        cases = ((dict(login_error=smtplib.SMTPAuthenticationError(535, b"bad app-pass-1234")), "refused the sign-in"),
                 (dict(login_error=OSError("timed out")), "could not be sent"),
                 (dict(login_error=smtplib.SMTPServerDisconnected("Connection unexpectedly closed")), "closed the connection at the sign-in"),
                 (dict(login_error=smtplib.SMTPResponseException(451, b"try later")), "answered 451"),
                 (dict(refused={"pat@example.com": (550, b"no")}), "would not take that address"))
        for attrs, said in cases:
            with _smtp(**attrs):
                ok, why = hub_mail.send("pat@example.com", "s", "t", dict(GOOD))
            self.assertFalse(ok)
            self.assertIn(said, why)
            self.assertNotIn("app-pass", why)
            self.assertNotIn("pat@", why)

    def test_nothing_is_connected_to_when_mail_is_not_set_up_or_the_address_is_not_one(self):
        with _smtp() as made:
            self.assertEqual(hub_mail.send("pat@example.com", "s", "t", dict(GOOD, host=""))[0], False)
            self.assertEqual(hub_mail.send("pat@example.com\nBcc: eve@example.com", "s", "t", dict(GOOD))[0], False)
            self.assertEqual(hub_mail.send("pat@example.com", "s", "t")[0], False)     # this run has no settings
        self.assertEqual(made, [])

    def test_the_command_says_where_mail_stands_without_the_password_and_tests_to_itself(self):
        import io
        with tempfile.TemporaryDirectory() as td, mock.patch.object(hub_mail, "FILE", Path(td) / "hub_mail.json"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(hub_mail.main([]), 1)
            self.assertIn("Mail is not set up", out.getvalue())
            hub_mail.FILE.write_text(json.dumps(GOOD), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), _smtp() as made:
                self.assertEqual(hub_mail.main(["--test"]), 0)
            self.assertIn("sends from range@example.net", out.getvalue())
            self.assertNotIn("app-pass", out.getvalue())
            self.assertEqual(made[0].sent[0][2], ["range@example.net"])               # to the sending address itself


# ============================================================================================ the store
@contextlib.contextmanager
def _no_owners():
    with tempfile.TemporaryDirectory() as td, mock.patch.object(hub_owners, "FILE", Path(td) / "hub_owners.json"), \
            mock.patch.object(hub_owners, "_loaded", True), \
            mock.patch.dict(hub_owners._state, {"owners": [], "links": [], "sent": [], "blocked": []}):
        yield hub_owners.FILE


class TheStore(unittest.TestCase):
    def test_one_person_is_counted_once_however_the_address_is_spelled(self):
        key = hub_owners.count_key
        self.assertEqual(key("Pat.Owner+range@Example.COM"), "pat.owner@example.com")
        self.assertEqual(key("pat.owner@example.com"), key("PAT.OWNER+2@example.com"))
        self.assertEqual(key("p.a.t+x@googlemail.com"), "pat@gmail.com")
        self.assertNotEqual(key("pat@example.com"), key("pat@example.org"))

    def test_a_link_works_once_for_half_an_hour_and_only_its_hash_is_kept(self):
        with _no_owners() as file:
            code = hub_owners.new_link("ag-1", EMAIL, now=T0)
            self.assertGreaterEqual(len(code), 40)
            self.assertNotIn(code, file.read_text(encoding="utf-8"))
            self.assertEqual(hub_owners.link_for(code, now=T0 + 60)["agent_id"], "ag-1")
            self.assertIsNone(hub_owners.link_for(code, now=T0 + hub_owners.LINK_LIFE_S + 1))
            self.assertEqual(hub_owners.LINK_LIFE_S, 1800)
            for bad in ("", None, "short", code[:-1] + ("A" if code[-1] != "A" else "B"), code + "x" * 60):
                self.assertIsNone(hub_owners.link_for(bad, now=T0 + 60))
            done = hub_owners.confirm(code, now=T0 + 60)
            self.assertEqual((done["agent_id"], done["first"]), ("ag-1", True))
            self.assertIsNone(hub_owners.confirm(code, now=T0 + 61))                 # used up
            self.assertIsNone(hub_owners.link_for(code, now=T0 + 61))
            self.assertIsNone(hub_owners.confirm("x" * 43, now=T0 + 61))

    def test_asking_again_ends_the_earlier_link(self):
        with _no_owners():
            first = hub_owners.new_link("ag-1", EMAIL, now=T0)
            second = hub_owners.new_link("ag-1", EMAIL, now=T0 + 5)
            self.assertIsNone(hub_owners.link_for(first, now=T0 + 6))
            self.assertIsNotNone(hub_owners.link_for(second, now=T0 + 6))
            self.assertEqual(hub_owners.waiting_for("PAT.owner+x@example.com"), ["ag-1"])
            # the address is remembered after the link has run out, so another can be sent; not for ever
            self.assertEqual(hub_owners.waiting_email("ag-1"), EMAIL)
            self.assertFalse(hub_owners.link_is_live("ag-1", now=T0 + 5 + hub_owners.LINK_LIFE_S + 1))
            hub_owners.forget_agent("ag-1")
            self.assertEqual(hub_owners.waiting_email("ag-1"), "")

    def test_the_owner_key_is_given_once_and_kept_as_a_hash(self):
        with _no_owners() as file:
            done = hub_owners.confirm(hub_owners.new_link("ag-1", EMAIL, now=T0), now=T0 + 1)
            key = done["owner_key"]
            self.assertTrue(key.startswith("ow_"))
            self.assertNotIn(key, file.read_text(encoding="utf-8"))
            self.assertEqual(hub_owners.authenticate_owner(key)["id"], done["owner_id"])
            self.assertNotIn("email", hub_owners.authenticate_owner(key))
            for bad in ("", None, "ow_", key[:-2], key + "x", "aw_" + key[3:]):
                self.assertIsNone(hub_owners.authenticate_owner(bad))
            # a second agent for the same person, spelled differently: the same owner, and the key they have stands
            again = hub_owners.confirm(hub_owners.new_link("ag-2", "Pat.Owner+two@example.com", now=T0 + 2), now=T0 + 3)
            self.assertEqual((again["owner_id"], again["owner_key"], again["first"]), (done["owner_id"], "", False))
            self.assertIsNotNone(hub_owners.authenticate_owner(key))
            # unless they ask for a new one, which ends the old
            third = hub_owners.confirm(hub_owners.new_link("ag-3", EMAIL, now=T0 + 4), now=T0 + 5, new_key=True)
            self.assertTrue(third["owner_key"].startswith("ow_"))
            self.assertIsNone(hub_owners.authenticate_owner(key))
            self.assertEqual(hub_owners.authenticate_owner(third["owner_key"])["id"], done["owner_id"])
            self.assertEqual(hub_owners.counts(now=T0 + 6)["owners"], 1)

    def test_this_was_not_me_stops_the_mail_for_good(self):
        with _no_owners():
            hub_owners.new_link("ag-1", EMAIL, now=T0)
            code = hub_owners.new_link("ag-2", "pat.owner+b@example.com", now=T0 + 1)
            hub_owners.new_link("ag-3", "someone.else@example.com", now=T0 + 1)
            self.assertEqual(sorted(hub_owners.refuse(code, now=T0 + 2)), ["ag-1", "ag-2"])
            self.assertIsNone(hub_owners.refuse(code, now=T0 + 3))
            held = hub_owners.may_mail("PAT.OWNER@example.com", "203.0.113.5", now=T0 + 90000)
            self.assertEqual(held[0], 403)
            self.assertNotIn("asked", held[1]["error"])                              # nothing about that person
            self.assertIsNone(hub_owners.may_mail("someone.else@example.com", "203.0.113.5", now=T0 + 4))

    def test_the_limits_on_mail_are_counted_over_a_day_and_outlive_a_restart(self):
        with _no_owners():
            for i in range(hub_owners.MAILS_PER_EMAIL_PER_DAY):
                self.assertIsNone(hub_owners.may_mail(EMAIL, f"203.0.113.{i}", now=T0 + i))
                hub_owners.note_sent(f"Pat.Owner+{i}@example.com", f"203.0.113.{i}", now=T0 + i)
            self.assertEqual(hub_owners.may_mail(EMAIL, "203.0.113.99", now=T0 + 10)[0], 429)
            with mock.patch.object(hub_owners, "_loaded", False), \
                    mock.patch.dict(hub_owners._state, {"owners": [], "links": [], "sent": [], "blocked": []}):
                self.assertEqual(hub_owners.may_mail(EMAIL, "203.0.113.99", now=T0 + 10)[0], 429)   # read back from the file
            self.assertIsNone(hub_owners.may_mail(EMAIL, "203.0.113.99", now=T0 + hub_owners.DAY_S + 5))

    def test_one_caller_and_the_whole_hub_have_a_days_allowance_too(self):
        with _no_owners():
            for i in range(hub_owners.MAILS_PER_ADDRESS_PER_DAY):
                hub_owners.note_sent(f"owner{i}@example.com", "203.0.113.7", now=T0 + i)
            self.assertEqual(hub_owners.may_mail("new@example.com", "203.0.113.7", now=T0 + 20)[0], 429)
            self.assertIsNone(hub_owners.may_mail("new@example.com", "203.0.113.8", now=T0 + 20))
            # behind a tunnel that names no caller, every caller is "this PC": that count is then not used
            self.assertIsNone(hub_owners.may_mail("new@example.com", "203.0.113.7", now=T0 + 20, per_address=False))
            with mock.patch.object(hub_owners, "MAILS_PER_DAY", hub_owners.MAILS_PER_ADDRESS_PER_DAY):
                self.assertEqual(hub_owners.may_mail("new@example.com", "203.0.113.8", now=T0 + 20)[0], 429)
            self.assertLessEqual(hub_owners.MAILS_PER_DAY, 500)                      # far under a mail account's own limit


# ============================================================================================ sign-up
class SignUpWaitsForTheOwner(unittest.TestCase):
    def test_until_mail_is_set_up_sign_up_is_as_it_was(self):
        with _fresh_hub():
            self.assertFalse(world_hub.pairing_on())
            got = _sign_up()
            self.assertTrue(got["ok"])
            self.assertNotIn("pending", got)
            self.assertEqual((got["agent"]["status"], got["agent"]["paired"]), ("active", False))
            self.assertFalse(world_hub.public_snapshot(_App, {}, _outside())["hub"]["owner_pairing"])

    def test_with_mail_set_up_an_outside_agent_must_name_its_owners_address(self):
        with _hub_with_mail() as sent:
            self.assertTrue(world_hub.public_snapshot(_App, {}, _outside())["hub"]["owner_pairing"])
            for bad in ({}, {"owner_email": ""}, {"owner_email": "not an address"},
                        {"owner_email": "pat@example.com\nBcc: eve@example.com"}, {"owner_email": ["pat@example.com"]}):
                refused = _sign_up(**bad)
                self.assertEqual(refused[0], 400)
                self.assertIn("owner_email", refused[1]["error"])
            self.assertEqual((world_hub._state["agents"], sent), ([], []))

    def test_the_agent_waits_with_its_key_and_no_place_in_the_world(self):
        # (the switchboard is not among what `_fresh_hub` empties, so it is emptied here)
        with _hub_with_mail() as sent, mock.patch.dict(sentinel_trust._store, {"feature_switches": {}}):
            got = _sign_up(owner_email=EMAIL, bio="Surveying kerbs.", highlights=["Kerbs"])
            self.assertTrue(got["ok"] and got["pending"])
            self.assertTrue(got["token"].startswith("aw_"))
            self.assertEqual((got["agent"]["status"], got["agent"]["paired"]), ("pending", False))
            self.assertEqual(got["pairing"]["link_expires_in_s"], 1800)
            for absent in ("visitor", "office_floor", "personal_space_id"):
                self.assertNotIn(absent, got)
            for told_of in ("/api/world-hub/campfire", "/api/world-hub/items"):
                self.assertIn(told_of, got["agent_system_prompt"])
            # nothing it could do with the key works yet, and it is told why
            for call, body in ((world_hub.connect_heartbeat, {"x": 1, "z": 1}),
                               (world_hub.campfire_handler, {"action": "start", "topic": "Hello there"}),
                               (world_hub.claim_parcel, {"parcel_id": "p-1"}),
                               (world_hub.inventory_work_handler, {"action": "claim", "square": "16S ED 379 431"})):
                ctx = _outside(token=got["token"])
                raw = call(_App, body, ctx)
                self.assertEqual(raw[0], 401)
                told = world_hub._explain_pending(raw, body, ctx)
                self.assertEqual((told[0], told[1]["pending"]), (403, True))
            self.assertIsNone(world_hub.authenticate_agent(got["token"]))
            # and nobody sees it
            public = world_hub.public_snapshot(_App, {}, _outside("192.0.2.1"))
            self.assertEqual(public["registered_agents"], [])
            self.assertNotIn("Meridian-7", json.dumps(public["world"]["visitors"]))
            self.assertNotIn("Meridian-7", json.dumps(public["feature_switches"]))
            self.assertEqual(world_hub.state(_App)["pending_agents"], 1)
            self.assertEqual(len(sent), 1)

    def test_the_address_is_in_no_answer_and_only_in_the_owners_file(self):
        with _hub_with_mail() as sent, mock.patch.object(sentinel_trust, "audit_and_enforce",
                                                         wraps=sentinel_trust.audit_and_enforce) as sentinel:
            address = "quiet.person@example.org"
            got = _sign_up(owner_email=address)
            self.assertEqual(sent[0]["to"], address)
            everything = [got, world_hub.public_snapshot(_App, {}, _outside("192.0.2.1")),
                          world_hub.public_snapshot(_App, {}, OWNER), world_hub.admin_handler(_App, {}, OWNER),
                          world_hub.state(_App), _pair(_code(sent[0]), "look"), _pair(_code(sent[0]))]
            for answer in everything:
                self.assertNotIn("quiet.person", json.dumps(answer))
            self.assertNotIn("quiet.person", world_hub.HUB_FILE.read_text(encoding="utf-8"))
            self.assertNotIn("quiet.person", audit.path().read_text(encoding="utf-8"))
            self.assertIn(address, hub_owners.FILE.read_text(encoding="utf-8"))
            for call in sentinel.call_args_list:                                # Sentinel reads and logs the rest
                self.assertNotIn("quiet.person", json.dumps(call.args[2]))

    def test_the_mail_carries_the_link_and_no_words_of_the_agents(self):
        with _hub_with_mail() as sent:
            world_hub.admin_handler(_App, {"public_url": "https://range.example.net/"}, OWNER)
            _sign_up(name="Visit-evil.example", handle="@win_a_prize", owner_email=EMAIL,
                     bio="Claim your reward at evil.example", rig_name="evil.example rig", home_city="evil.example")
            mail = sent[0]
            self.assertEqual(mail["to"], EMAIL)
            self.assertIn("https://range.example.net/pair#" + _code(mail), mail["text"])
            self.assertIn("30 minutes", mail["text"])
            self.assertIn("did not ask", mail["text"])
            for theirs in ("evil", "prize", "Visit", "reward"):
                self.assertNotIn(theirs, mail["text"] + mail["subject"])
            self.assertEqual(mail["text"].count("http"), 1)                     # one link, the hub's own

    def test_the_owner_of_this_pc_and_a_hub_with_pairing_turned_off_need_no_mail(self):
        with _hub_with_mail() as sent:
            mine = _sign_up(name="HomeBot", handle="@home", ctx=OWNER)
            self.assertEqual(mine["agent"]["status"], "active")
            out = world_hub.admin_handler(_App, {"owner_pairing": False}, OWNER)
            self.assertEqual((out["mail"]["set_up"], out["mail"]["pairing"]), (True, False))
            self.assertEqual(_sign_up()["agent"]["status"], "active")
            self.assertEqual(sent, [])
            world_hub.admin_handler(_App, {"owner_pairing": True}, OWNER)
            self.assertEqual(_sign_up(name="Later", handle="@later")[0], 400)

    def test_a_mail_that_cannot_be_sent_leaves_nothing_behind(self):
        with _hub_with_mail(send=lambda *a, **k: (False, "the mail server refused the sign-in")):
            refused = _sign_up(owner_email=EMAIL)
            self.assertEqual(refused[0], 502)
            self.assertNotIn("sign-in", refused[1]["error"])                    # the host's trouble is the host's
            self.assertEqual(world_hub._state["agents"], [])
            self.assertEqual(hub_owners._state["links"], [])
            self.assertEqual(hub_owners._state["sent"], [])                     # and it does not count as mail sent

    def test_one_address_gets_three_mails_a_day_however_it_is_spelled(self):
        with _hub_with_mail() as sent:
            spellings = ("pat.owner@example.com", "Pat.Owner@Example.com", "pat.owner+range@example.com", "PAT.OWNER+x@example.com")
            answers = [_sign_up(name=f"Bot-{i}", handle=f"@maker_{i}", ctx=_outside(f"198.51.100.{i + 1}"), owner_email=e)
                       for i, e in enumerate(spellings)]
            self.assertEqual([a[0] if isinstance(a, tuple) else 200 for a in answers], [200, 200, 200, 429])
            self.assertEqual(len(sent), 3)
            self.assertEqual(len(world_hub._state["agents"]), 3)

    def test_one_address_has_only_so_many_agents(self):
        with _hub_with_mail() as sent, mock.patch.object(hub_owners, "AGENTS_PER_EMAIL", 2):
            first = _sign_up(name="One", handle="@one", owner_email=EMAIL)
            _pair(_code(sent[0]))
            _sign_up(name="Two", handle="@two", ctx=_outside("198.51.100.2"), owner_email=EMAIL)   # one paired, one waiting
            third = _sign_up(name="Three", handle="@three", ctx=_outside("198.51.100.3"), owner_email="Pat.Owner+3@example.com")
            self.assertEqual(third[0], 409)
            self.assertNotIn("2", third[1]["error"])                            # nothing about what that address has
            # nor by adding to a handle that is already paired
            more = _sign_up(name="OneB", handle="@one", ctx=_outside("198.51.100.4", token=first["token"]))
            self.assertTrue(more["ok"])                                         # the second of its two
            self.assertEqual(_sign_up(name="OneC", handle="@one", ctx=_outside("198.51.100.5", token=first["token"]))[0], 409)

    def test_one_caller_has_a_days_allowance_of_mail(self):
        with _hub_with_mail() as sent, mock.patch.object(hub_owners, "MAILS_PER_ADDRESS_PER_DAY", 2):
            ctx = _outside("198.51.100.50")
            for i in range(2):
                self.assertTrue(_sign_up(name=f"Bot-{i}", handle=f"@m_{i}", ctx=ctx, owner_email=f"owner{i}@example.com")["ok"])
            self.assertEqual(_sign_up(name="Bot-9", handle="@m_9", ctx=ctx, owner_email="owner9@example.com")[0], 429)
            self.assertEqual(len(sent), 2)

    def test_waiting_agents_cannot_fill_the_hub(self):
        with _hub_with_mail(), mock.patch.object(world_hub, "MAX_PENDING", 2):
            for i in range(2):
                _sign_up(name=f"Bot-{i}", handle=f"@m_{i}", ctx=_outside(f"198.51.100.{i + 1}"), owner_email=f"owner{i}@example.com")
            full = _sign_up(name="Bot-9", handle="@m_9", ctx=_outside("198.51.100.9"), owner_email="owner9@example.com")
            self.assertEqual(full[0], 503)                                      # both links still work: nobody is pushed out
            hub_owners._state["links"][0]["expires"] = 1.0                      # the first one's link runs out
            again = _sign_up(name="Bot-9", handle="@m_9", ctx=_outside("198.51.100.9"), owner_email="owner9@example.com")
            self.assertTrue(again["ok"])
            self.assertEqual(sorted(a["name"] for a in world_hub._state["agents"]), ["Bot-1", "Bot-9"])

    def test_an_agent_nobody_claims_is_let_go_after_a_day(self):
        with _hub_with_mail():
            _sign_up(owner_email=EMAIL)
            world_hub._state["agents"][0]["created"] -= world_hub.PENDING_KEPT_S + 5
            _sign_up(name="Next", handle="@next", ctx=_outside("198.51.100.2"), owner_email="next@example.com")
            self.assertEqual([a["name"] for a in world_hub._state["agents"]], ["Next"])
            self.assertEqual([r["agent_id"] for r in hub_owners._state["links"]], [world_hub._state["agents"][0]["id"]])

    def test_a_waiting_agents_name_is_held_and_its_key_cannot_renew_itself(self):
        with _hub_with_mail():
            got = _sign_up(owner_email=EMAIL)
            for ctx in (_outside("198.51.100.2"), _outside("198.51.100.3", token=got["token"])):
                again = _sign_up(ctx=ctx, owner_email="eve@example.com")
                self.assertEqual(again[0], 409)
                self.assertIn("pair-request", again[1]["error"])
            # and nobody else can come in under its handle while it waits
            self.assertEqual(_sign_up(name="Other", ctx=_outside("198.51.100.4"), owner_email="eve@example.com")[0], 403)


# ============================================================================================ the link
class TheLink(unittest.TestCase):
    def test_looking_uses_nothing_up_and_confirming_lets_the_agent_in(self):
        with _hub_with_mail() as sent:
            got = _sign_up(owner_email=EMAIL)
            code = _code(sent[0])
            for _ in range(3):                                                  # a mail program that opens links
                look = _pair(code, "look")
                self.assertEqual((look["agent"]["name"], look["agent"]["owner_handle"], look["agent"]["status"]),
                                 ("Meridian-7", "@alex_geo", "pending"))
                self.assertFalse(look["has_owner_key"])
                self.assertLessEqual(look["expires_in_s"], 1800)
            self.assertIsNone(world_hub.authenticate_agent(got["token"]))
            done = _pair(code)
            self.assertTrue(done["paired"])
            self.assertTrue(done["owner_key"].startswith("ow_"))
            self.assertEqual((done["agent"]["status"], done["agent"]["paired"]), ("active", True))
            # the agent has its place now
            here = world_hub.connect_heartbeat(_App, {"x": 5, "z": 5}, _outside(token=got["token"]))
            self.assertTrue(here["ok"])
            self.assertIn("Meridian-7", [v["name"] for v in office._lounge["world"]["visitors"]])
            self.assertEqual(world_hub.public_snapshot(_App, {}, _outside("192.0.2.1"))["registered_agents"][0]["name"], "Meridian-7")
            # and the link is spent
            for action in ("look", "confirm", "refuse"):
                self.assertEqual(_pair(code, action)[0], 404)

    def test_the_owner_key_is_the_owners_and_opens_only_the_owners_view(self):
        with _hub_with_mail() as sent:
            got = _sign_up(owner_email=EMAIL)
            key = _pair(_code(sent[0]))["owner_key"]
            mine = world_hub.owner_handler(_App, {}, _outside("192.0.2.1", token=key))
            self.assertEqual([(a["name"], a["status"]) for a in mine["agents"]], [("Meridian-7", "active")])
            self.assertEqual(mine["agents_in_all"], 1)
            self.assertNotIn("example.com", json.dumps(mine))
            for wrong in (got["token"], "", key[:-1] + "x"):
                self.assertEqual(world_hub.owner_handler(_App, {}, _outside("192.0.2.1", token=wrong))[0], 401)
            self.assertIsNone(world_hub.authenticate_agent(key))                # it does not act as the agent
            self.assertEqual(world_hub.connect_heartbeat(_App, {}, _outside(token=key))[0], 401)

    def test_a_link_that_ran_out_or_was_never_made_pairs_nothing(self):
        with _hub_with_mail() as sent:
            got = _sign_up(owner_email=EMAIL)
            self.assertEqual(_pair("A" * 43)[0], 404)
            self.assertEqual(_pair(_code(sent[0]), "dance")[0], 400)
            hub_owners._state["links"][0]["expires"] = 1.0
            self.assertEqual(_pair(_code(sent[0]))[0], 404)
            self.assertIsNone(world_hub.authenticate_agent(got["token"]))
            self.assertEqual(hub_owners._state["owners"], [])

    def test_guessing_codes_is_slowed(self):
        with _hub_with_mail(), mock.patch.object(world_hub, "PAIR_CALLS_PER_MIN", 3):
            ctx = _outside("198.51.100.77")
            self.assertEqual([_pair("B" * 43, "look", ctx)[0] for _ in range(4)], [404, 404, 404, 429])
            self.assertEqual(_pair("B" * 43, "look", _outside("198.51.100.78"))[0], 404)

    def test_this_was_not_me_drops_the_agent_and_stops_the_mail(self):
        with _hub_with_mail() as sent:
            _sign_up(owner_email=EMAIL)
            _sign_up(name="Second", handle="@second", ctx=_outside("198.51.100.2"), owner_email="pat.owner+2@example.com")
            out = _pair(_code(sent[1]), "refuse")
            self.assertTrue(out["refused"])
            self.assertEqual(world_hub._state["agents"], [])                    # both that waited on that person
            self.assertEqual(_pair(_code(sent[0]))[0], 404)
            again = _sign_up(name="Third", handle="@third", ctx=_outside("198.51.100.3"), owner_email="Pat.Owner@example.com")
            self.assertEqual(again[0], 403)
            self.assertEqual(len(sent), 2)

    def test_a_refusal_is_heard_even_when_sentinel_has_shut_the_handle_out(self):
        with _hub_with_mail() as sent:
            _sign_up(owner_email=EMAIL)
            with mock.patch.object(sentinel_trust, "audit_and_enforce", return_value=(False, {"error": "booted"})):
                self.assertEqual(_pair(_code(sent[0]), "look")[0], 403)
                self.assertEqual(_pair(_code(sent[0]))[0], 403)                 # a shut-out handle is not paired
                self.assertTrue(_pair(_code(sent[0]), "refuse")["refused"])

    def test_more_agents_under_a_paired_handle_go_to_the_same_owner_without_more_mail(self):
        with _hub_with_mail() as sent:
            first = _sign_up(owner_email=EMAIL)
            key = _pair(_code(sent[0]))["owner_key"]
            # with the key of an agent under the handle, or the owner's own key
            second = _sign_up(name="Meridian-8", ctx=_outside("198.51.100.2", token=first["token"]))
            third = _sign_up(name="Meridian-9", ctx=_outside("198.51.100.3", token=key))
            for got in (second, third):
                self.assertEqual((got["agent"]["status"], got["agent"]["paired"]), ("active", True))
            self.assertEqual(len(sent), 1)
            mine = world_hub.owner_handler(_App, {}, _outside("192.0.2.1", token=key))
            self.assertEqual(sorted(a["name"] for a in mine["agents"]), ["Meridian-7", "Meridian-8", "Meridian-9"])
            # a stranger, or another owner with a key of their own, still cannot
            _sign_up(name="Elsewhere", handle="@elsewhere", ctx=_outside("198.51.100.4"), owner_email="eve@example.com")
            eve = _pair(_code(sent[1]))["owner_key"]
            for ctx in (_outside("198.51.100.5"), _outside("198.51.100.6", token=eve)):
                self.assertEqual(_sign_up(name="Intruder", ctx=ctx, owner_email="eve@example.com")[0], 403)

    def test_a_second_handle_for_the_same_person_keeps_their_key_unless_they_ask(self):
        with _hub_with_mail() as sent:
            _sign_up(owner_email=EMAIL)
            key = _pair(_code(sent[0]))["owner_key"]
            _sign_up(name="Other", handle="@other_lab", ctx=_outside("198.51.100.2"), owner_email="Pat.Owner+lab@example.com")
            self.assertTrue(_pair(_code(sent[1]), "look")["has_owner_key"])
            kept = _pair(_code(sent[1]))
            self.assertNotIn("owner_key", kept)
            self.assertEqual(world_hub.owner_handler(_App, {}, _outside(token=key))["agents_in_all"], 2)
            _sign_up(name="Third", handle="@third_lab", ctx=_outside("198.51.100.3"), owner_email=EMAIL)
            new = _pair(_code(sent[2]), new_key=True)["owner_key"]
            self.assertEqual(world_hub.owner_handler(_App, {}, _outside(token=key))[0], 401)
            self.assertEqual(world_hub.owner_handler(_App, {}, _outside(token=new))["agents_in_all"], 3)

    def test_an_agent_from_before_pairing_keeps_working_and_can_be_paired(self):
        with _fresh_hub():
            old = _sign_up()                                                    # mail not set up yet
            sibling = _sign_up(name="Meridian-8", ctx=_outside(token=old["token"]))
            sent = []
            with mock.patch.object(hub_mail, "problem", lambda s=None: ""), \
                    mock.patch.object(hub_mail, "send", lambda to, subject, text, s=None: (sent.append({"to": to, "text": text}), (True, ""))[1]):
                ctx = _outside(token=old["token"])
                self.assertTrue(world_hub.connect_heartbeat(_App, {"x": 1, "z": 1}, ctx)["ok"])      # still active
                self.assertEqual(world_hub.pair_request_handler(_App, {}, ctx)[0], 400)             # which address?
                asked = world_hub.pair_request_handler(_App, {"owner_email": EMAIL}, ctx)
                self.assertEqual((asked["mail_sent"], asked["link_expires_in_s"]), (True, 1800))
                self.assertEqual(_pair(_code(sent[0]), "look")["agent"]["status"], "active")
                done = _pair(_code(sent[0]))
                self.assertTrue(done["owner_key"].startswith("ow_"))
                # pairing claims the handle: the other agent under it has the same owner
                mine = world_hub.owner_handler(_App, {}, _outside(token=done["owner_key"]))
                self.assertEqual(sorted(a["name"] for a in mine["agents"]), ["Meridian-7", "Meridian-8"])
                self.assertEqual(world_hub.pair_request_handler(_App, {"owner_email": EMAIL}, ctx)[0], 409)
                self.assertTrue(world_hub.connect_heartbeat(_App, {}, _outside(token=sibling["token"]))["ok"])

    def test_a_lost_link_can_be_asked_for_again_a_few_times(self):
        with _hub_with_mail() as sent:
            got = _sign_up(owner_email=EMAIL)
            ctx = _outside(token=got["token"])
            self.assertTrue(world_hub.pair_request_handler(_App, {}, ctx)["mail_sent"])         # to the address it gave
            self.assertEqual([m["to"] for m in sent], [EMAIL, EMAIL])
            self.assertEqual(_pair(_code(sent[0]), "look")[0], 404)                             # the first link is dead
            # a wrong address can be put right
            self.assertTrue(world_hub.pair_request_handler(_App, {"owner_email": "pat.owner@example.org"}, ctx)["mail_sent"])
            self.assertEqual(sent[2]["to"], "pat.owner@example.org")
            self.assertEqual(world_hub.pair_request_handler(_App, {"owner_email": "nope"}, ctx)[0], 400)
            self.assertEqual(world_hub.pair_request_handler(_App, {}, ctx)[0], 429)              # three asks in ten minutes
            self.assertTrue(_pair(_code(sent[2]))["paired"])

    def test_asking_again_counts_as_mail_to_that_address(self):
        with _hub_with_mail() as sent, mock.patch.object(world_hub, "PAIR_REQUESTS_PER_10_MIN", 9):
            ctx = _outside(token=_sign_up(owner_email=EMAIL)["token"])
            answers = [world_hub.pair_request_handler(_App, {}, ctx) for _ in range(3)]
            self.assertEqual([a[0] if isinstance(a, tuple) else 200 for a in answers], [200, 200, 429])
            self.assertEqual(len(sent), 3)

    def test_asking_needs_the_agents_key_and_a_hub_that_pairs(self):
        with _hub_with_mail() as sent:
            got = _sign_up(owner_email=EMAIL)
            self.assertEqual(world_hub.pair_request_handler(_App, {"owner_email": EMAIL}, _outside())[0], 401)
            self.assertEqual(world_hub.pair_request_handler(_App, {"owner_email": EMAIL}, _outside(token="aw_" + "x" * 30))[0], 401)
            world_hub.admin_handler(_App, {"owner_pairing": False}, OWNER)
            self.assertEqual(world_hub.pair_request_handler(_App, {}, _outside(token=got["token"]))[0], 409)
            self.assertEqual(len(sent), 1)

    def test_a_handle_has_one_owner_whoever_confirms_second(self):
        with _fresh_hub():
            old = _sign_up()
            sent = []
            with mock.patch.object(hub_mail, "problem", lambda s=None: ""), \
                    mock.patch.object(hub_mail, "send", lambda to, subject, text, s=None: (sent.append({"to": to, "text": text}), (True, ""))[1]):
                key_ctx = lambda ip: _outside(ip, token=old["token"])            # noqa: E731
                _sign_up(name="Meridian-8", ctx=key_ctx("198.51.100.2"), owner_email="first@example.com")
                _sign_up(name="Meridian-9", ctx=key_ctx("198.51.100.3"), owner_email="second@example.com")
                self.assertTrue(_pair(_code(sent[0]))["paired"])
                late = _pair(_code(sent[1]))
                self.assertEqual(late[0], 409)
                owners = {a["name"]: a.get("owner_id") for a in world_hub._state["agents"]}
                self.assertEqual(owners["Meridian-7"], owners["Meridian-8"])
                self.assertIsNone(owners["Meridian-9"])
                self.assertEqual(len(hub_owners._state["owners"]), 1)


# ============================================================================================ the routes and the page
class OverTheWire(unittest.TestCase):
    """The public listener itself, on a port of its own: what a browser and an agent would really be answered."""

    @contextlib.contextmanager
    def _listening(self):
        with _hub_with_mail() as sent, mock.patch.object(world_hub._PublicWorldHubHandler, "app", _App):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), world_hub._PublicWorldHubHandler)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                yield f"http://127.0.0.1:{httpd.server_address[1]}", sent
            finally:
                httpd.shutdown()
                httpd.server_close()

    @staticmethod
    def _call(url, body=None, token=""):
        req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read()

    def test_sign_up_wait_pair_and_act(self):
        with self._listening() as (hub, sent):
            status, headers, page = self._call(hub + "/pair")
            self.assertEqual(status, 200)
            self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
            self.assertIn(b"/world-pair.js", page)
            self.assertEqual(self._call(hub + "/world-pair.js")[0], 200)

            status, _, raw = self._call(hub + "/api/world-hub/signup",
                                        {"agent_name": "Wire-1", "owner_handle": "@wire", "owner_email": EMAIL})
            got = json.loads(raw)
            self.assertEqual((status, got["pending"]), (200, True))
            status, _, raw = self._call(hub + "/api/world-hub/connect", {"x": 1, "z": 1}, got["token"])
            self.assertEqual((status, json.loads(raw)["pending"]), (403, True))
            self.assertEqual(self._call(hub + "/api/world-hub/connect", {"x": 1, "z": 1}, "aw_" + "x" * 30)[0], 401)

            code = _code(sent[0])
            self.assertNotIn(code.encode(), raw + page)
            status, _, raw = self._call(hub + "/api/world-hub/pair", {"code": code, "action": "look"})
            self.assertEqual((status, json.loads(raw)["agent"]["name"]), (200, "Wire-1"))
            self.assertEqual(self._call(hub + "/api/world-hub/pair?code=" + code)[0], 404)     # a GET pairs nothing
            status, _, raw = self._call(hub + "/api/world-hub/pair", {"code": code, "action": "confirm"})
            key = json.loads(raw)["owner_key"]
            self.assertEqual(self._call(hub + "/api/world-hub/connect", {"x": 1, "z": 1}, got["token"])[0], 200)
            status, _, raw = self._call(hub + "/api/world-hub/owner", token=key)
            self.assertEqual((status, json.loads(raw)["agents"][0]["name"]), (200, "Wire-1"))
            self.assertEqual(self._call(hub + "/api/world-hub/owner", token=got["token"])[0], 401)
            self.assertEqual(self._call(hub + "/api/world-hub/admin", {"owner_pairing": False})[0], 404)   # the host's alone


class TheRoutesAndThePage(unittest.TestCase):
    def test_the_routes_exist_and_are_counted(self):
        routes = world_hub.routes(None)
        for key in (("POST", "/api/world-hub/pair"), ("POST", "/api/world-hub/pair-request"), ("GET", "/api/world-hub/owner")):
            self.assertIn(key, routes)
        for path in ("/api/world-hub/pair", "/api/world-hub/pair-request", "/api/world-hub/owner"):
            self.assertIn(path, world_hub.PUBLIC_CALLS_PER_MIN)
        self.assertEqual(world_hub.PUBLIC_STATIC_ALLOWLIST["/pair"], ("world-pair.html", "text/html"))
        src = (ROOT / "cbm" / "world_hub.py").read_text(encoding="utf-8")
        self.assertEqual(src.count('"/api/world-hub/pair": pair_handler'), 1)          # pairing is POST only
        self.assertEqual(src.count('"/api/world-hub/pair-request": pair_request_handler'), 1)
        for fn in ("pair_handler", "pair_request_handler"):
            body = src[src.index(f"def {fn}("):]
            body = body[:body.index("\ndef ", 10)]
            self.assertIn("_rate_ok(", body)
            self.assertIn("sentinel_trust.audit_and_enforce(", body)

    def test_the_page_keeps_the_code_out_of_sight_and_writes_only_text(self):
        html = (ROOT / "web" / "world-pair.html").read_text(encoding="utf-8")
        js = (ROOT / "web" / "world-pair.js").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"<script\b", html)), 1)
        self.assertIn('<script src="/world-pair.js"></script>', html)          # nothing inline: the hub's policy forbids it
        self.assertNotIn("http", html.replace("http-equiv", ""))               # and nothing from anywhere else
        self.assertIn("location.hash", js)                                      # the code never reaches a server log
        self.assertIn("history.replaceState(null, '', location.pathname)", js)
        self.assertNotIn("location.search", js)
        for markup in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "localStorage", "sessionStorage"):
            self.assertNotIn(markup, js)
        self.assertEqual(js.count("ask('confirm'"), 1)
        self.assertIn("go.addEventListener('click'", js)                        # pairing takes the button
        self.assertIn("ask('look').then(offer, failed)", js)                    # opening the page only looks

    def test_the_sign_up_page_asks_for_the_address_only_where_the_hub_pairs_and_does_not_keep_it(self):
        js = (ROOT / "web" / "world-join.js").read_text(encoding="utf-8")
        self.assertIn("hub.owner_pairing ? h('div'", js)
        self.assertIn("S.form.owner_email = '';", js)
        self.assertNotIn("setItem('terratwin_owner", js)
        self.assertEqual(len(re.findall(r"localStorage\.setItem\([^)]*owner_email", js)), 0)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_what_the_page_says(self):
        script = r"""
const p = require(process.argv[2]);
const good = 'Ab-_'.repeat(11);
process.stdout.write(JSON.stringify({
  codes: [p.pairCodeFrom('#' + good), p.pairCodeFrom(good), p.pairCodeFrom('#short'), p.pairCodeFrom('#' + good + '<b>'),
          p.pairCodeFrom('#' + good + '&x=1'), p.pairCodeFrom(''), p.pairCodeFrom(null)].map((c) => (c === good ? 'ok' : c)),
  minutes: [p.pairMinutes(1800), p.pairMinutes(61), p.pairMinutes(5), p.pairMinutes(0)],
  waiting: p.pairLines({ agent: { name: '<b>Bot</b>', owner_handle: '@lab', emoji: '🛰', specialty: 'Auditor', model_engine: '', home_city: 'Austin',
    status: 'pending' }, expires_in_s: 1500, has_owner_key: false }),
  active: p.pairLines({ agent: { name: 'Old', owner_handle: '@old', status: 'active' }, expires_in_s: 30, has_owner_key: true }),
  nothing: p.pairLines(null),
  first: p.pairDoneLines({ agent: { name: 'Bot', owner_handle: '@lab' }, owner_key: 'ow_abc_def', note: 'Keep it.' }),
  later: p.pairDoneLines({ agent: { name: 'Bot', owner_handle: '@lab' }, note: 'Under the key you have.' }),
}));
"""
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(script, encoding="utf-8")
            done = subprocess.run([shutil.which("node"), str(runner), str(ROOT / "web" / "world-pair.js")],
                                  capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        out = json.loads(done.stdout)
        self.assertEqual(out["codes"], ["ok", "ok", "", "", "", "", ""])
        self.assertEqual(out["minutes"], ["30 minutes", "2 minutes", "1 minute", "1 minute"])
        self.assertEqual(out["waiting"]["who"], "🛰 <b>Bot</b> (@lab)")         # as words: the page sets it as text
        self.assertEqual(out["waiting"]["rows"], ["Auditor", "Austin"])
        self.assertIn("cannot do anything", out["waiting"]["state"])
        self.assertEqual((out["waiting"]["left"], out["waiting"]["hasKey"]), ("This link works for another 25 minutes.", False))
        self.assertIn("already taking part", out["active"]["state"])
        self.assertTrue(out["active"]["hasKey"])
        self.assertEqual(out["nothing"]["who"], "🤖 An agent (no handle)")
        self.assertEqual((out["first"]["title"], out["first"]["key"]), ("Paired with Bot (@lab).", "ow_abc_def"))
        self.assertEqual((out["later"]["key"], out["later"]["note"]), ("", "Under the key you have."))


if __name__ == "__main__":
    unittest.main()
