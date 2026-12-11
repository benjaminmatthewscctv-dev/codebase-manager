"""Updates for the Dispatch app on the owner's phone, handed out by this manager.

One build of the app is "published" at a time: a copy of its APK in data/app/ with a small record beside it
(current.json: version, size, SHA-256). The record's version is part of /api/state, which the phone's watcher
already asks for every 15 seconds, so a phone hears of a new build without anything being pushed at it: the app
shows "an update is ready", and when the owner says so it downloads the file from here, checks it and hands it to
Android's own installer.

What keeps this from being a way to put something else on the phone:
  - only a paired device is answered (the routes below sit behind the device token like every other);
  - the app checks the file's SHA-256 against the record it was shown, that it is the same app (package name),
    newer than the one installed, and signed with the same key as the one installed;
  - Android itself refuses an update that is not signed with the installed app's key, and asks the owner to
    confirm every install. The app never asks to install without that confirmation.
The signing key is on this PC, so somebody who controls this PC could still publish a build of their own; the
confirmation on the phone, and noticing an update nobody at the PC published, is what is left then.

Publishing is done at the PC only: `python cbm.py app publish <file.apk>` (there is no route for it).
Standard library only.
"""
import hashlib
import json
import os
import shutil
import struct
import time
import zipfile
from pathlib import Path

from . import config
from .server import Stream

PACKAGE = "com.cyberdeck.dispatch"
MAX_APK = 200 * 1024 * 1024
PUBLIC = ("code", "name", "size", "sha256", "notes", "published")


def folder():
    return config.DATA / "app"


# ---------------------------------------------------------------- reading an APK's own version
def _pool_string(data, at, utf8):
    if utf8:
        n = data[at]
        at += 2 if n & 0x80 else 1                      # the length in characters, not needed
        n = data[at]
        if n & 0x80:
            n = ((n & 0x7F) << 8) | data[at + 1]
            at += 2
        else:
            at += 1
        return data[at:at + n].decode("utf-8", "replace")
    n = struct.unpack_from("<H", data, at)[0]
    at += 2
    if n & 0x8000:
        n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", data, at)[0]
        at += 2
    return data[at:at + 2 * n].decode("utf-16-le", "replace")


def manifest_facts(apk_path):
    """-> {"package", "code", "name"} read from the APK's compiled AndroidManifest.xml. ValueError when the file is
    not an APK this can read."""
    try:
        with zipfile.ZipFile(apk_path) as z:
            data = z.read("AndroidManifest.xml")
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        raise ValueError(f"not an Android package: {e}") from None
    try:
        return _manifest(data)
    except (struct.error, IndexError) as e:
        raise ValueError(f"its manifest could not be read: {e}") from None


def _manifest(data):
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != 0x0003:
        raise ValueError("its manifest is not in the compiled form")
    pos = struct.unpack_from("<H", data, 2)[0]
    strings, resids = [], []
    text = lambda i: strings[i] if 0 <= i < len(strings) else ""
    while pos + 8 <= len(data):
        ctype, hsize, size = struct.unpack_from("<HHI", data, pos)
        if size < 8:
            break
        if ctype == 0x0001:                             # the string pool
            count, _styles, flags, start, _ = struct.unpack_from("<IIIII", data, pos + 8)
            offsets = struct.unpack_from(f"<{count}I", data, pos + hsize)
            strings = [_pool_string(data, pos + start + o, bool(flags & 0x100)) for o in offsets]
        elif ctype == 0x0180:                           # which attribute each of the first strings names
            resids = list(struct.unpack_from(f"<{(size - hsize) // 4}I", data, pos + hsize))
        elif ctype == 0x0102:                           # an element opens
            _ns, name, astart, asize, acount = struct.unpack_from("<IIHHH", data, pos + hsize)
            if text(name) == "manifest":
                out = {}
                for i in range(acount):
                    at = pos + hsize + astart + i * asize
                    _ans, aname, raw, _vsize, _zero, vtype, value = struct.unpack_from("<IIIHBBI", data, at)
                    key, rid = text(aname), (resids[aname] if aname < len(resids) else 0)
                    if key == "versionCode" or rid == 0x0101021B:
                        out["code"] = int(value)
                    elif key == "versionName" or rid == 0x0101021C:
                        out["name"] = text(raw) if raw != 0xFFFFFFFF else (text(value) if vtype == 3 else str(value))
                    elif key == "package":
                        out["package"] = text(raw) if raw != 0xFFFFFFFF else text(value)
                if not out.get("package") or "code" not in out:
                    raise ValueError("its manifest names no package or version")
                out.setdefault("name", str(out["code"]))
                return out
        pos += size
    raise ValueError("its manifest has no <manifest> element")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- the published build
def current():
    """The record of the published build, or None. A record whose file has gone or changed size counts as none."""
    try:
        rec = json.loads((folder() / "current.json").read_text(encoding="utf-8"))
        if not isinstance(rec, dict) or int(rec["code"]) < 1:
            return None
        if (folder() / rec["file"]).stat().st_size != rec["size"]:
            return None
        return rec
    except (OSError, ValueError, KeyError, TypeError):
        return None


def publish(apk_path, notes="", force=False):
    """Make this APK the build phones are offered. -> the record. ValueError says why not."""
    src = Path(apk_path)
    if not src.is_file():
        raise ValueError(f"there is no file {src}")
    size = src.stat().st_size
    if not 0 < size <= MAX_APK:
        raise ValueError("the file is empty or larger than 200 MB")
    facts = manifest_facts(src)
    if facts["package"] != PACKAGE:
        raise ValueError(f"that is {facts['package']}, not the Dispatch app ({PACKAGE})")
    had = current()
    if had and facts["code"] <= had["code"] and not force:
        raise ValueError(f"version {facts['name']} (code {facts['code']}) is not newer than the published "
                         f"{had['name']} (code {had['code']}); a phone would not take it")
    folder().mkdir(parents=True, exist_ok=True)
    name = "".join(c for c in facts["name"] if c.isalnum() or c in ".-_")[:24] or str(facts["code"])
    dest = folder() / f"Dispatch-{name}-{facts['code']}.apk"
    if src.resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    rec = {"code": facts["code"], "name": facts["name"], "size": dest.stat().st_size, "sha256": sha256_of(dest),
           "notes": " ".join(str(notes or "").split())[:600], "published": time.time(), "file": dest.name}
    tmp = folder() / "current.json.tmp"
    tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    os.replace(tmp, folder() / "current.json")
    for old in folder().glob("Dispatch-*.apk"):
        if old.name != dest.name:
            try:
                old.unlink()
            except OSError:
                pass
    return rec


def withdraw():
    """Stop offering a build. The file is left where it is."""
    try:
        (folder() / "current.json").unlink()
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- the manager's hooks
def state(app):
    """Part of /api/state: the version on offer and nothing else (0 when no build is published)."""
    rec = current()
    return {"code": rec["code"], "name": rec["name"]} if rec else {"code": 0, "name": ""}


def routes(app):
    def latest(app, p, ctx):
        rec = current()
        return {k: rec[k] for k in PUBLIC} if rec else {"code": 0}

    def apk(app, p, ctx):
        rec = current()
        if not rec:
            return 404, {"error": "no build of the app is published on this PC"}
        # The app names the build it was shown; a different one published meanwhile is not sent in its place.
        if str(p.get("code") or rec["code"]) != str(rec["code"]):
            return 409, {"error": "that build is no longer the one on offer", "code": rec["code"]}
        try:
            f = open(folder() / rec["file"], "rb")
        except OSError:
            return 404, {"error": "the published file has gone"}

        def chunks():
            left = rec["size"]
            while left > 0:
                block = f.read(min(256 * 1024, left))
                if not block:
                    break
                left -= len(block)
                yield block

        head = [("Content-Type", "application/vnd.android.package-archive"),
                ("Content-Disposition", f'attachment; filename="{rec["file"]}"'),
                ("Cache-Control", "private, no-store")]
        return Stream(200, head, chunks(), rec["size"], f.close)

    return {("GET", "/api/app/latest"): latest, ("GET", "/api/app/apk"): apk}


# ---------------------------------------------------------------- command line
def cmd_app(a, cfg):
    if a.what == "publish":
        if not a.apk:
            print("Which file? python cbm.py app publish <file.apk>")
            return 2
        try:
            rec = publish(a.apk, a.notes or "", a.force)
        except ValueError as e:
            print(f"Not published: {e}")
            return 1
        print(f"Published Dispatch {rec['name']} (code {rec['code']}, {rec['size'] / 1e6:.1f} MB).")
        print(f"  SHA-256 {rec['sha256']}")
        print("  Paired phones are told with their next look at the PC (the watcher asks every 15 seconds).")
        return 0
    if a.what == "withdraw":
        print("No build is on offer any more." if withdraw() else "No build was on offer.")
        return 0
    rec = current()
    if not rec:
        print("No build of the app is published. python cbm.py app publish <file.apk>")
        return 0
    print(f"On offer: Dispatch {rec['name']} (code {rec['code']}, {rec['size'] / 1e6:.1f} MB), published "
          f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(rec['published']))}")
    print(f"  file    {folder() / rec['file']}")
    print(f"  SHA-256 {rec['sha256']}")
    if rec.get("notes"):
        print(f"  notes   {rec['notes']}")
    return 0


def add_cli(sub):
    p = sub.add_parser("app", help="the build of the Dispatch app that paired phones are offered as an update")
    p.add_argument("what", nargs="?", default="status", choices=("status", "publish", "withdraw"))
    p.add_argument("apk", nargs="?", help="for publish: the APK file")
    p.add_argument("--notes", help="a line the phone shows with the update")
    p.add_argument("--force", action="store_true", help="publish even if it is not newer than the published one")
    return {"app": cmd_app}
