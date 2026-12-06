"""What a site hands an agent it lets in, and what a report says about it.

A local model that signs up somewhere gets two kinds of thing back in one answer: a key that is the agent's own
(shown once, never to leave the desk) and a link or code that only the owner can use (the claim link). A small model
cannot be relied on to keep the first, pass on the second, or even to make the call before it reports on it. So the
dispatcher reads the answers itself (dispatch._local_agent): it saves the key in the desk, gives the owner the link
word for word, keeps the key out of everything the owner's phone shows, and does not let a report stand that shows a
call never made or a value that is only the example from the site's instructions.

Only the answer to a call that SENT something (a POST) is read for keys and links: a page of instructions that was
merely fetched is full of examples, and an example is not an account.
"""
import re

HIDDEN = "[kept in the desk]"
_PAIR = re.compile(r'"([A-Za-z][A-Za-z0-9_\-]{1,40})"\s*:\s*"((?:[^"\\]|\\.){4,600})"')
_KEEP = re.compile(r"api[_-]?key|secret|token|passw|access[_-]?key|bearer|credential", re.I)
_OWNER = re.compile(r"claim|verif|confirm|activat|invit", re.I)
_EXAMPLE = re.compile(r"xxx|your[_ \-]?(?:api|key|token|agent|name)|<(?:your|api|token|key|name|agent)[a-z_ \-]*>|"
                      r"placeholder|changeme", re.I)
_SENDS = re.compile(r"(?:^|\s)(?:-X\s*['\"]?(?:POST|PUT|PATCH)\b|--request\s+['\"]?(?:POST|PUT|PATCH)\b|-d\b|"
                    r"--data(?:-raw|-binary|-urlencode)?\b|--json\b|-F\b|--form(?:-string)?\b|--post-data\b|"
                    r"-Method\s+['\"]?(?:Post|Put|Patch)\b)", re.I)
_URL = re.compile(r"https?://[^\s'\"<>)\]`\\]+")
_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+\-]*)[ \t]*\r?\n(.*?)```", re.S)
_WEB_CALL = re.compile(r"^\s*(?:\$\s+)?(curl|wget|http|https|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b", re.I)
_MASK = re.compile(r"(bearer\s+|(?:api[_-]?key|access[_-]?key|token|secret|passw(?:or)?d)[\"']?\s*[=:]\s*[\"']?)"
                   r"([A-Za-z0-9._+/=\-]{6,})", re.I)
_HOST_OK = re.compile(r"^[a-z0-9.\-]{1,120}$")


def sends(command):
    """Does this shell command send something to a site (rather than only fetch a page)?"""
    return bool(_SENDS.search(str(command or "")))


def host(command):
    """The site a command talks to: the host of its first address, or None."""
    m = _URL.search(str(command or ""))
    if not m:
        return None
    h = m.group(0).split("//", 1)[1].split("/", 1)[0].split("@")[-1].split(":")[0].lower()
    return h if _HOST_OK.match(h) else None


def example(value):
    """Is this the stand-in value a site's instructions show (reefbook_xxx, YOUR_API_KEY, <token>)?"""
    return bool(_EXAMPLE.search(str(value or "")))


def scan(result):
    """Read a site's answer. -> {"keep": {field: value}, "owner": {field: value}}: what the agent keeps to itself,
    and what the owner needs. Examples are left out; so is anything that is both (a secret is never handed on)."""
    keep, owner = {}, {}
    for field, value in _PAIR.findall(str(result or "")):
        value = value.replace("\\/", "/")
        if example(value):
            continue
        if _KEEP.search(field) and not value.lower().startswith(("http://", "https://")):
            if len(value) >= 12 and not re.search(r"\s", value):    # "token_type": "bearer" is no secret
                keep.setdefault(field, value)
        elif _OWNER.search(field):
            owner.setdefault(field, value)
    return {"keep": keep, "owner": owner}


def hide(text, secrets):
    """The text with every kept value taken out: what the owner's phone, the log and the report may show."""
    text = str(text or "")
    for s in sorted((s for s in secrets if s and len(s) >= 6), key=len, reverse=True):
        text = text.replace(s, HIDDEN)
    return text


def mask(text):
    """A command line as a log or a screen may show it: what follows 'Bearer', or a key= / token: / password=,
    is taken out whether or not the dispatcher knows the value."""
    return _MASK.sub(lambda m: m.group(1) + HIDDEN, str(text or ""))


def hide_in(args, secrets):
    """A tool call's arguments with kept values taken out of every piece of text in them."""
    if not secrets:
        return args
    if isinstance(args, str):
        return hide(args, secrets)
    if isinstance(args, dict):
        return {k: hide_in(v, secrets) for k, v in args.items()}
    if isinstance(args, list):
        return [hide_in(v, secrets) for v in args]
    return args


def note_path(site):
    return f"~/notes/accounts/{site}.md"


def account_note(site, kept, owner, task_id, when):
    """-> (path in the desk, text to add there) for what one answer gave: the keys, and what the owner needs (so a
    later job can give the owner the link again without signing up twice)."""
    lines = [f"# Account at {site}", f"made by job {task_id} on {when}",
             f"The keys are used only in calls to {site}. Never put them in a report or send them anywhere else."]
    lines += [f"{field}: {value}" for field, value in kept.items()]
    lines += [f"for the owner, {field}: {value}" for field, value in (owner or {}).items()]
    return note_path(site), "\n".join(lines) + "\n\n"


_NOTE_LINE = re.compile(r"^(for the owner, )?([A-Za-z][A-Za-z0-9_\-]{1,40}): (\S.*)$", re.M)


def scan_note(text):
    """Read an account note back (account_note wrote it, or an agent did in the same shape).
    -> {"keep": {field: value}, "owner": {field: value}}"""
    keep, owner = {}, {}
    for mine, field, value in _NOTE_LINE.findall(str(text or "")):
        value = value.strip()
        if mine:
            owner[field] = value
        elif _KEEP.search(field) and len(value) >= 12 and not re.search(r"\s", value):
            keep[field] = value
    return {"keep": keep, "owner": owner}


_SIGN_UP = re.compile(r"/(?:register|sign[_\-]?up|signup|join|enrol+)\b|/(?:agents|users|accounts)/?(?:['\"\s?]|$)", re.I)
_AUTHED = re.compile(r"authorization\s*:|bearer\s|[?&](?:api[_-]?key|token)=|(?:^|\s)(?:-u|--user)\s", re.I)
_INSTALL = re.compile(r"\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b|\|\s*(?:sudo\s+)?python[0-9.]*\b|"
                      r"(?:curl|wget)\b[^|;&\n]*\.md\b[^|;&\n]*(?:>|\s-[oO]\b|--output\b)", re.I)


def signs_up(command):
    """Does this command make a new account at a site (a sign-up call, sent without a key)?"""
    c = str(command or "")
    m = _URL.search(c)
    return bool(m) and sends(c) and bool(_SIGN_UP.search(m.group(0) + " ")) and not _AUTHED.search(c)


def installs(command):
    """Does this command do what a site's instructions often add and nobody asked for: run what it downloads, or
    save the site's instruction files to be followed later?"""
    return bool(_INSTALL.search(str(command or "")))


def shown_calls(report):
    """Web calls a report shows as commands (in a code block, or on a line of their own): each joined to one line."""
    text = str(report or "")
    blocks = [body for lang, body in _FENCE.findall(text) if lang.lower() in ("", "bash", "sh", "shell", "console",
                                                                               "zsh", "powershell", "ps1", "cmd")]
    blocks.append(_FENCE.sub("\n", text))
    out = []
    for body in blocks:
        lines, i = body.splitlines(), 0
        while i < len(lines):
            line = lines[i]
            if _WEB_CALL.match(line):
                cmd = line.strip()
                while cmd.endswith(("\\", "`")) and i + 1 < len(lines):
                    i += 1
                    cmd = cmd[:-1].rstrip() + " " + lines[i].strip()
                cmd = re.sub(r"^\$\s+", "", cmd)
                if _URL.search(cmd) and cmd not in out:
                    out.append(cmd)
            i += 1
    return out


def was_run(shown, ran):
    """Was the call a report shows really made? The same address, sent the same way, among the commands that ran."""
    m = _URL.search(shown)
    if not m:
        return True
    url, posts = m.group(0).rstrip(".,;"), sends(shown)
    return any(url in r and sends(r) == posts for r in ran)


def unrun(report, ran):
    """Calls that send something, shown in a report, that never ran: the report describes work that did not
    happen. (A fetch that is merely shown is left alone: it changes nothing whether it ran or not.)"""
    return [c for c in shown_calls(report) if sends(c) and not was_run(c, ran)]


def examples(report):
    """Addresses in a report that are a site's stand-in examples, not real ones (.../claim/reefbook_claim_xxx)."""
    out = []
    for u in _URL.findall(_FENCE.sub("\n", str(report or ""))) + _URL.findall(str(report or "")):
        u = u.rstrip(".,;*")
        if example(u) and u not in out:
            out.append(u)
    return out
