"""Text that only this Windows user, on this PC, can read back (Windows' own data protection, DPAPI).

For what has to be kept between two starts but should not lie readable in a file: a copied disk, a backup or another
user of the PC gets nothing from it. It is no wall against a program that runs as the same user: Windows opens it for
that one too. Elsewhere than on Windows there is no such thing in the standard library, and nothing is made up for it:
`available()` is False there and callers keep the text in memory only.
"""
import base64
import sys

_NO_WINDOW = 0x1   # CRYPTPROTECT_UI_FORBIDDEN: fail rather than ask on the screen
_PURPOSE = b"codebase-manager integrations v1"   # mixed in, so that text sealed for something else is not taken


def available():
    return sys.platform == "win32"


def _call(name, data):
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    def blob(raw):
        held = ctypes.create_string_buffer(raw, len(raw))
        return Blob(len(raw), ctypes.cast(held, ctypes.POINTER(ctypes.c_char))), held

    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    fn, ptr = getattr(crypt, name), ctypes.POINTER(Blob)
    fn.argtypes = [ptr, ctypes.c_void_p, ptr, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ptr]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes, kernel.LocalFree.restype = [ctypes.c_void_p], ctypes.c_void_p
    (given, _held), (purpose, _held2), out = blob(data), blob(_PURPOSE), Blob()
    if not fn(ctypes.byref(given), None, ctypes.byref(purpose), None, None, _NO_WINDOW, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), f"Windows could not do {name}")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


def seal(text):
    """-> the text, unreadable to anyone but this user on this PC (base64)."""
    return base64.b64encode(_call("CryptProtectData", text.encode("utf-8"))).decode("ascii")


def unseal(sealed):
    """-> the text again. OSError or ValueError when it was sealed by someone else, elsewhere, or is damaged."""
    return _call("CryptUnprotectData", base64.b64decode(sealed, validate=True)).decode("utf-8")
