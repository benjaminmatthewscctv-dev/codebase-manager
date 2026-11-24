"""Run a command sealed, so that testing in the workroom cannot harm the PC.

Windows gives every process an integrity level and every file a label. A process at Low integrity can read what the
owner can read, but it can write only to files and folders labelled Low: nothing else on any drive, not the owner's
profile, not the registry. A sealed command runs at Low integrity with its privileges removed, inside a job that caps
its memory and process count, runs it below normal priority, keeps it away from the clipboard, the desktop and the
display settings, and ends every process it started when the command ends.

What the seal does not do: it does not hide files (a sealed command reads whatever the owner's account can read) and
it does not cut the network. It stops changes, not reading.

Only the launcher process (`cbm.py room exec`) calls run(): handles marked inheritable in the calling process are
inherited by the sealed command, and a fresh launcher has none but its own output.

Standard library only (ctypes). Windows only: on other systems sealed() says why not and nothing is run.
"""
import ctypes
import os
import subprocess
import sys

LOW_SID = "S-1-16-4096"
LABEL = "(OI)(CI)L"            # low label, inherited by everything created inside
DEFAULT_LIMITS = {"memory_mb": 8192, "processes": 128}


class SealError(Exception):
    pass


def supported():
    return sys.platform == "win32"


def label(path):
    """Label a folder Low, so sealed commands may write inside it. Files created in it afterwards inherit the label."""
    if not supported():
        raise SealError("sealing needs Windows")
    def icacls(*args):
        r = subprocess.run(["icacls", str(path), *args], capture_output=True, text=True, creationflags=0x08000000)
        return r.returncode, (r.stderr or r.stdout).strip()[:200]

    code, said = icacls("/setintegritylevel", LABEL)
    if code != 0:
        # Relabelling needs full control. On a data drive the folder's creator owns it but holds only "modify",
        # so the owner is first given full control of this one folder (the owner's own, just made for the room).
        who = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             creationflags=0x08000000).stdout.strip().rsplit(",", 1)[-1].strip('"')
        if who.startswith("S-1-"):
            icacls("/grant", f"*{who}:(OI)(CI)F")
            code, said = icacls("/setintegritylevel", LABEL)
    if code != 0:
        raise SealError(f"could not label {path}: {said}")


if supported():
    import msvcrt
    from ctypes import wintypes as w

    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", w.DWORD)]

    class _TOKEN_MANDATORY_LABEL(ctypes.Structure):
        _fields_ = [("Label", _SID_AND_ATTRIBUTES)]

    class _STARTUPINFO(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
                    ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
                    ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
                    ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
                    ("lpReserved2", ctypes.c_void_p), ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE),
                    ("hStdError", w.HANDLE)]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]

    class _SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", w.BOOL)]

    class _BASIC_LIMITS(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes",
                                                   "OtherBytes")]

    class _EXTENDED_LIMITS(ctypes.Structure):
        _fields_ = [("Basic", _BASIC_LIMITS), ("Io", _IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _UI_LIMITS(ctypes.Structure):
        _fields_ = [("UIRestrictionsClass", w.DWORD)]

    _H = w.HANDLE
    _adv.OpenProcessToken.argtypes = [_H, w.DWORD, ctypes.POINTER(_H)]
    _adv.CreateRestrictedToken.argtypes = [_H, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, w.DWORD,
                                           ctypes.c_void_p, ctypes.POINTER(_H)]
    _adv.DuplicateTokenEx.argtypes = [_H, w.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(_H)]
    _adv.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    _adv.GetLengthSid.argtypes = [ctypes.c_void_p]
    _adv.GetLengthSid.restype = w.DWORD
    _adv.SetTokenInformation.argtypes = [_H, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    _adv.CreateProcessAsUserW.argtypes = [_H, w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD,
                                          ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(_STARTUPINFO),
                                          ctypes.POINTER(_PROCESS_INFORMATION)]
    _k32.GetCurrentProcess.restype = _H
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    _k32.CreateJobObjectW.restype = _H
    _k32.SetInformationJobObject.argtypes = [_H, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [_H, _H]
    _k32.TerminateJobObject.argtypes = [_H, w.UINT]
    _k32.ResumeThread.argtypes = [_H]
    _k32.TerminateProcess.argtypes = [_H, w.UINT]
    _k32.WaitForSingleObject.argtypes = [_H, w.DWORD]
    _k32.GetExitCodeProcess.argtypes = [_H, ctypes.POINTER(w.DWORD)]
    _k32.CloseHandle.argtypes = [_H]
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, _H]
    _k32.CreateFileW.restype = _H

    def _check(ok, what):
        if not ok:
            err = ctypes.get_last_error()
            raise SealError(f"{what} failed: {ctypes.FormatError(err).strip()} (Windows error {err})")

    def _low_token():
        """A copy of this process's token with its privileges removed and its integrity level set to Low."""
        own, restricted, primary = _H(), _H(), _H()
        sid = ctypes.c_void_p()
        try:
            # TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY | TOKEN_QUERY | TOKEN_ADJUST_DEFAULT
            _check(_adv.OpenProcessToken(_k32.GetCurrentProcess(), 0x0002 | 0x0001 | 0x0008 | 0x0080,
                                         ctypes.byref(own)), "OpenProcessToken")
            _check(_adv.CreateRestrictedToken(own, 0x1, 0, None, 0, None, 0, None, ctypes.byref(restricted)),
                   "CreateRestrictedToken")           # 0x1 = DISABLE_MAX_PRIVILEGE
            _check(_adv.DuplicateTokenEx(restricted, 0x02000000, None, 2, 1, ctypes.byref(primary)),
                   "DuplicateTokenEx")                # MAXIMUM_ALLOWED, SecurityImpersonation, TokenPrimary
            _check(_adv.ConvertStringSidToSidW(LOW_SID, ctypes.byref(sid)), "ConvertStringSidToSid")
            tml = _TOKEN_MANDATORY_LABEL()
            tml.Label.Sid, tml.Label.Attributes = sid, 0x20            # SE_GROUP_INTEGRITY
            _check(_adv.SetTokenInformation(primary, 25, ctypes.byref(tml),      # 25 = TokenIntegrityLevel
                                            ctypes.sizeof(tml) + _adv.GetLengthSid(sid)), "SetTokenInformation")
            token, primary = primary, _H()
            return token
        finally:
            for h in (own, restricted, primary):
                if h:
                    _k32.CloseHandle(h)
            if sid:
                _k32.LocalFree(sid)

    def _job(limits):
        job = _k32.CreateJobObjectW(None, None)
        _check(job, "CreateJobObject")
        info = _EXTENDED_LIMITS()
        # KILL_ON_JOB_CLOSE | JOB_MEMORY | PRIORITY_CLASS | ACTIVE_PROCESS | DIE_ON_UNHANDLED_EXCEPTION
        info.Basic.LimitFlags = 0x2000 | 0x200 | 0x20 | 0x8 | 0x400
        info.Basic.PriorityClass = 0x4000                                       # BELOW_NORMAL_PRIORITY_CLASS
        info.Basic.ActiveProcessLimit = max(1, int(limits["processes"]))
        info.JobMemoryLimit = max(64, int(limits["memory_mb"])) * 1024 * 1024
        _check(_k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)),
               "SetInformationJobObject (limits)")
        # No clipboard, no display or system settings, no other desktop, no logging the owner off or shutting down.
        ui = _UI_LIMITS(0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x20 | 0x40 | 0x80)
        _check(_k32.SetInformationJobObject(job, 4, ctypes.byref(ui), ctypes.sizeof(ui)),
               "SetInformationJobObject (desktop)")
        return job

    def _std(fd):
        """This process's own output handle, made inheritable; None when it has none."""
        try:
            h = msvcrt.get_osfhandle(fd)
            os.set_handle_inheritable(h, True)
            return h
        except (OSError, ValueError):
            return None

    def _nul(write):
        sa = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), None, True)
        h = _k32.CreateFileW("NUL", 0x40000000 if write else 0x80000000, 0x3, ctypes.byref(sa), 3, 0, None)
        _check(h and h != _H(-1).value, "opening NUL")
        return h

    def run(argv, cwd, env, timeout=None, limits=None):
        """Run argv sealed, its output going where this process's output goes. -> (exit code, timed out)"""
        limits = {**DEFAULT_LIMITS, **(limits or {})}
        cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(a) for a in argv]))
        clean_env = {}
        for k, v in env.items():
            if k and "=" not in k[1:] and "\0" not in str(v):
                clean_env[k.upper()] = (k, v)
        block = ctypes.create_unicode_buffer(
            "".join(f"{k}={v}\0" for _, (k, v) in sorted(clean_env.items())) + "\0")
        opened = []
        token = job = None
        pi = _PROCESS_INFORMATION()
        try:
            token, job = _low_token(), _job(limits)
            si = _STARTUPINFO()
            # lpDesktop="" avoids user32.dll 0xC0000142 (STATUS_DLL_INIT_FAILED) when PowerShell/.NET starts at Low
            # integrity from a background/non-interactive session while keeping CREATE_NO_WINDOW + job UI limits intact.
            si.cb, si.dwFlags, si.lpDesktop = ctypes.sizeof(si), 0x100, ""      # STARTF_USESTDHANDLES
            si.hStdInput = _nul(False)
            opened.append(si.hStdInput)
            for name, fd in (("hStdOutput", 1), ("hStdError", 2)):
                h = _std(fd)
                if h is None:
                    h = _nul(True)
                    opened.append(h)
                setattr(si, name, h)
            # CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW: it joins the job before it runs
            _check(_adv.CreateProcessAsUserW(token, None, cmdline, None, None, True, 0x4 | 0x400 | 0x08000000,
                                             block, str(cwd), ctypes.byref(si), ctypes.byref(pi)),
                   "starting the sealed command")
            if not _k32.AssignProcessToJobObject(job, pi.hProcess):
                err = ctypes.get_last_error()
                _k32.TerminateProcess(pi.hProcess, 1)
                raise SealError(f"could not put the command in its job: {ctypes.FormatError(err).strip()}")
            _k32.ResumeThread(pi.hThread)
            wait = 0xFFFFFFFF if not timeout else max(1, int(timeout * 1000))
            timed_out = _k32.WaitForSingleObject(pi.hProcess, wait) == 0x102       # WAIT_TIMEOUT
            if timed_out:
                _k32.TerminateJobObject(job, 124)
                _k32.WaitForSingleObject(pi.hProcess, 5000)
            code = w.DWORD(1)
            _k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
            return (124 if timed_out else code.value), timed_out
        finally:
            for h in (pi.hThread, pi.hProcess, token):
                if h:
                    _k32.CloseHandle(h)
            if job:
                _k32.CloseHandle(job)              # ends whatever the command left running
            for h in opened:
                _k32.CloseHandle(h)
    class _TCPROW(ctypes.Structure):
        _fields_ = [("state", w.DWORD), ("local_addr", w.DWORD), ("local_port", w.DWORD), ("remote_addr", w.DWORD),
                    ("remote_port", w.DWORD), ("pid", w.DWORD)]

    _ip = ctypes.WinDLL("iphlpapi", use_last_error=True)
    _ip.GetExtendedTcpTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.DWORD), w.BOOL, w.ULONG, ctypes.c_int,
                                        w.ULONG]
    _ip.GetExtendedTcpTable.restype = w.DWORD
    _k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    _k32.OpenProcess.restype = _H
    _adv.GetTokenInformation.argtypes = [_H, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    _adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    _adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    _adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, w.DWORD]
    _adv.GetSidSubAuthority.restype = ctypes.POINTER(w.DWORD)

    def _swap(port):
        return ((port & 0xFF) << 8) | ((port >> 8) & 0xFF)

    def _peer_pid(peer_port, server_port):
        """The process at the other end of a loopback connection to this server, or None."""
        size = w.DWORD(0)
        for _ in range(4):
            buf = ctypes.create_string_buffer(max(size.value, 1))
            rc = _ip.GetExtendedTcpTable(buf, ctypes.byref(size), False, 2, 4, 0)   # AF_INET, owner-pid connections
            if rc == 0:
                break
            if rc != 122:                                                         # ERROR_INSUFFICIENT_BUFFER
                return None
        else:
            return None
        count = w.DWORD.from_buffer(buf).value
        rows = (_TCPROW * count).from_buffer(buf, ctypes.sizeof(w.DWORD))
        want_local, want_remote = _swap(peer_port), _swap(server_port)
        for r in rows:
            if (r.local_port & 0xFFFF) == want_local and (r.remote_port & 0xFFFF) == want_remote \
                    and (r.local_addr & 0xFF) == 127:
                return r.pid
        return None

    def _integrity(pid):
        """-> (integrity level RID, is an app container), or None when the process cannot be asked."""
        proc = _k32.OpenProcess(0x1000, False, pid)                                 # QUERY_LIMITED_INFORMATION
        if not proc:
            return None
        token = _H()
        try:
            if not _adv.OpenProcessToken(proc, 0x0008, ctypes.byref(token)):
                return None
            need = w.DWORD(0)
            _adv.GetTokenInformation(token, 25, None, 0, ctypes.byref(need))
            buf = ctypes.create_string_buffer(need.value or 64)
            if not _adv.GetTokenInformation(token, 25, buf, len(buf), ctypes.byref(need)):
                return None
            sid = _TOKEN_MANDATORY_LABEL.from_buffer(buf).Label.Sid
            rid = _adv.GetSidSubAuthority(sid, _adv.GetSidSubAuthorityCount(sid).contents.value - 1).contents.value
            boxed = w.DWORD(0)
            _adv.GetTokenInformation(token, 29, ctypes.byref(boxed), 4, ctypes.byref(need))   # TokenIsAppContainer
            return rid, bool(boxed.value)
        finally:
            if token:
                _k32.CloseHandle(token)
            _k32.CloseHandle(proc)

    def peer(peer_port, server_port):
        """Who sent a request on this PC's own loopback: "owner" (an ordinary program of the owner's, a browser
        included), "sealed" (a command running in the workroom's seal) or "unknown" (it could not be told: the
        sender closed the connection or cannot be looked up). Only "owner" may change anything."""
        pid = _peer_pid(peer_port, server_port)
        if pid is None:
            return "unknown"
        got = _integrity(pid)
        if got is None:
            return "unknown"
        rid, boxed = got
        # A sealed command runs at Low integrity outside any app container. A browser's own sandboxed network
        # process is an app container, which the seal never is, so it is not mistaken for one.
        return "sealed" if rid < 0x2000 and not boxed else "owner"
else:
    def run(argv, cwd, env, timeout=None, limits=None):
        raise SealError("sealing needs Windows")

    def peer(peer_port, server_port):
        return "owner"
