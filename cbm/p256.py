"""Checking a phone's signature: ECDSA over the P-256 curve with SHA-256, verification only.

The phone signs with a key that never leaves its secure hardware and that works only after a fingerprint. This PC
holds the matching public key and needs just one operation: is this signature that key's signature of these bytes?
Verifying involves no secret, so plain integer arithmetic is enough and nothing here needs to run in constant time.

Standard library only, and no imports from the rest of the manager: the elevated helper loads this file on its own.
"""
import base64
import hashlib

P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
A = P - 3
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
# The fixed start of a P-256 public key in the form Android exports it (X.509 SubjectPublicKeyInfo), up to the point.
SPKI_HEAD = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")


class BadKey(ValueError):
    pass


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    (x1, y1), (x2, y2) = p, q
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        m = (3 * x1 * x1 + A) * pow(2 * y1, -1, P) % P
    else:
        m = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (m * m - x1 - x2) % P
    return x3, (m * (x1 - x3) - y1) % P


def _mul(k, point):
    out = None
    while k:
        if k & 1:
            out = _add(out, point)
        point = _add(point, point)
        k >>= 1
    return out


def _on_curve(pt):
    x, y = pt
    return 0 <= x < P and 0 <= y < P and (y * y - (x * x * x + A * x + B)) % P == 0


def public_key(spki_b64):
    """A public key as the phone sends it (base64 of SubjectPublicKeyInfo) -> the point (x, y)."""
    try:
        raw = base64.b64decode(str(spki_b64), validate=True)
    except ValueError:
        raise BadKey("the key is not base64")
    if len(raw) != len(SPKI_HEAD) + 65 or raw[:len(SPKI_HEAD)] != SPKI_HEAD or raw[len(SPKI_HEAD)] != 4:
        raise BadKey("not a P-256 public key")
    body = raw[len(SPKI_HEAD) + 1:]
    pt = int.from_bytes(body[:32], "big"), int.from_bytes(body[32:], "big")
    if not _on_curve(pt):
        raise BadKey("the key's point is not on the curve")
    return pt


def code(spki_b64):
    """The number that names a key: the phone shows it and the owner types it at the PC to enrol the key.
    Sixteen digits, so that another program cannot make a key of its own with the same number and have it
    enrolled in the phone's place (eight digits could be matched by trying keys for an hour)."""
    public_key(spki_b64)
    n = int.from_bytes(hashlib.sha256(base64.b64decode(spki_b64)).digest()[:8], "big") % 10 ** 16
    d = f"{n:016d}"
    return "-".join(d[i:i + 4] for i in range(0, 16, 4))


def _der_ints(sig):
    """A DER signature, SEQUENCE { INTEGER r, INTEGER s }, read strictly. -> (r, s) or None"""
    if len(sig) < 8 or len(sig) > 72 or sig[0] != 0x30 or sig[1] != len(sig) - 2:
        return None
    out, i = [], 2
    for _ in range(2):
        if i + 2 > len(sig) or sig[i] != 0x02:
            return None
        n = sig[i + 1]
        body = sig[i + 2:i + 2 + n]
        if n == 0 or n > 33 or len(body) != n or body[0] & 0x80:
            return None
        out.append(int.from_bytes(body, "big"))
        i += 2 + n
    return tuple(out) if i == len(sig) else None


def verify(spki_b64, message, signature_b64):
    """True only when signature_b64 (base64 DER) is this key's signature of message (bytes). Never raises."""
    try:
        q = public_key(spki_b64)
        rs = _der_ints(base64.b64decode(str(signature_b64), validate=True))
    except ValueError:
        return False
    if not rs:
        return False
    r, s = rs
    if not (0 < r < N and 0 < s < N):
        return False
    e = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, N)
    pt = _add(_mul(e * w % N, G), _mul(r * w % N, q))
    return pt is not None and pt[0] % N == r
