"""The mail the World Hub sends (cbm/hub_mail.py): one short plain-text message to one address, over SMTP.

The hub mails the owner of an outside agent a link that pairs the two (`cbm/hub_owners.py`). This module only
sends: who may be mailed, and how often, is decided by the caller.

Nothing about the mail account is in the code or in git. The settings are read from `data/hub_mail.json`:

    {"host": "smtp.gmail.com", "port": 587, "user": "<the account that signs in>", "password": "<its app password>",
     "from": "<the address the mail is from>", "from_name": "Open Range"}

or from the environment, which wins: OPEN_RANGE_SMTP_HOST, OPEN_RANGE_SMTP_PORT, OPEN_RANGE_SMTP_USER,
OPEN_RANGE_SMTP_PASSWORD, OPEN_RANGE_MAIL_FROM, OPEN_RANGE_MAIL_FROM_NAME. `user` and `password` may both be left
out for a relay that knows this PC by its address. Any SMTP service works: changing service is a change of settings.

The connection is always encrypted (STARTTLS, or TLS from the start on port 465) and is never made otherwise.

    python -m cbm.hub_mail          says whether the settings are complete (never the password)
    python -m cbm.hub_mail --test   sends one test message to the sending address itself
"""
import json
import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from . import config

FILE = config.DATA / "hub_mail.json"
ENV = {"host": "OPEN_RANGE_SMTP_HOST", "port": "OPEN_RANGE_SMTP_PORT", "user": "OPEN_RANGE_SMTP_USER",
       "password": "OPEN_RANGE_SMTP_PASSWORD", "from": "OPEN_RANGE_MAIL_FROM", "from_name": "OPEN_RANGE_MAIL_FROM_NAME"}
DEFAULT_PORT = 587
TIMEOUT_S = 12
SUBJECT_CHARS = 120
TEXT_CHARS = 4000

# One address, of the plain kind: letters, digits and . _ % + - before the @, a host name with a dot after it.
# Nothing that could carry a second address, a display name, a comment or a line break into a mail header.
_ADDRESS = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$")


def clean_address(text):
    """The address as it will be mailed to, or "" when it is not one plain address."""
    addr = str(text or "").strip()
    if len(addr) > 254 or not _ADDRESS.match(addr):
        return ""
    local = addr.split("@", 1)[0]
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return ""
    return addr


def settings():
    """The mail settings: the file, then the environment over it. Missing ones are "" (the port, DEFAULT_PORT)."""
    raw = {}
    try:
        got = json.loads(FILE.read_text(encoding="utf-8"))
        if isinstance(got, dict):
            raw = got
    except (OSError, ValueError):
        pass
    out = {k: str(os.environ.get(env) or raw.get(k) or "").strip() for k, env in ENV.items()}
    try:
        out["port"] = int(out["port"] or DEFAULT_PORT)
    except ValueError:
        out["port"] = 0
    return out


def problem(s=None):
    """"" when mail can be sent with these settings, else what is missing, in words (never the password)."""
    s = s or settings()
    if not s["host"]:
        return "no mail server is set (host)"
    if not re.match(r"^[A-Za-z0-9.\-]{1,253}$", s["host"]):
        return "the mail server's name is not a host name"
    if not 0 < s["port"] < 65536:
        return "the mail server's port is not a port number"
    if not clean_address(s["from"]):
        return "no sending address is set (from)"
    if bool(s["user"]) != bool(s["password"]):
        return "the sign-in is half set: give both user and password, or neither"
    if any(c in s["from_name"] for c in "\r\n"):
        return "the sender's name has a line break in it"
    return ""


def is_set_up():
    return not problem()


class SignInDropped(smtplib.SMTPException):
    """The server closed the connection when the sign-in was sent, instead of answering it."""


def _connect(s):
    """A signed-in, encrypted connection. Refuses a server that offers no encryption."""
    tls = ssl.create_default_context()
    if s["port"] == 465:
        conn = smtplib.SMTP_SSL(s["host"], s["port"], timeout=TIMEOUT_S, context=tls)
    else:
        conn = smtplib.SMTP(s["host"], s["port"], timeout=TIMEOUT_S)
        try:
            conn.ehlo()
            if not conn.has_extn("starttls"):
                raise smtplib.SMTPException("the mail server offers no encryption")
            conn.starttls(context=tls)
            conn.ehlo()
        except Exception:
            conn.close()
            raise
    try:
        if s["user"]:
            conn.login(s["user"], s["password"])
    except smtplib.SMTPServerDisconnected:
        # Gmail does this, where another server would answer 535, when the password is not one it takes from a
        # program: the account's own password instead of an app password, for one.
        conn.close()
        raise SignInDropped() from None
    except Exception:
        conn.close()
        raise
    return conn


def build(to, subject, text, s):
    """The message as it goes out: plain text, marked as sent by a program so that nothing answers it."""
    msg = EmailMessage()
    msg["From"] = formataddr((s["from_name"], s["from"])) if s["from_name"] else s["from"]
    msg["To"] = to
    msg["Subject"] = " ".join(str(subject or "").split())[:SUBJECT_CHARS]
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=s["from"].split("@", 1)[1])
    msg["Auto-Submitted"] = "auto-generated"
    msg["X-Auto-Response-Suppress"] = "All"
    msg.set_content(str(text or "")[:TEXT_CHARS])
    return msg


def send(to, subject, text, s=None):
    """Send one message to one address. -> (True, "") or (False, why). `why` never holds the password, and the
    address it was for is not written anywhere by this module."""
    s = s or settings()
    why = problem(s)
    if why:
        return False, "mail is not set up: " + why
    to = clean_address(to)
    if not to:
        return False, "that is not an address mail can be sent to"
    try:
        msg = build(to, subject, text, s)
        conn = _connect(s)
        try:
            refused = conn.send_message(msg, from_addr=s["from"], to_addrs=[to])
        finally:
            try:
                conn.quit()
            except (smtplib.SMTPException, OSError):
                pass
        if refused:
            return False, "the mail server would not take that address"
        return True, ""
    except smtplib.SMTPAuthenticationError:
        return False, "the mail server refused the sign-in"
    except SignInDropped:
        return False, ("the mail server closed the connection at the sign-in: it does not take this password from a "
                       "program (Gmail needs an app password, not the account's own)")
    except smtplib.SMTPRecipientsRefused:
        return False, "the mail server would not take that address"
    except smtplib.SMTPResponseException as e:
        return False, f"the mail server answered {e.smtp_code}"
    except (smtplib.SMTPException, ssl.SSLError, OSError, ValueError) as e:
        return False, "the mail could not be sent (" + type(e).__name__ + ")"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    s = settings()
    why = problem(s)
    if why:
        print("Mail is not set up: " + why + ".")
        print(f"Settings are read from {FILE} or the environment ({', '.join(ENV.values())}).")
        return 1
    signs_in = f"signs in as {s['user']}" if s["user"] else "does not sign in"
    print(f"Mail is set up: {s['host']}:{s['port']}, {signs_in}, sends from {s['from']}.")
    if "--test" in args:
        ok, why = send(s["from"], "Open Range mail test",
                       "This is a test message from the World Hub on this PC.\n\n"
                       "If it arrived from the address you expect, the mail settings work.\n", s)
        print("A test message was sent to the sending address itself." if ok else "The test message was not sent: " + why + ".")
        return 0 if ok else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
