"""Capacity: how many agents this PC can run at once, measured rather than assumed.

Three things limit a job, and each has its own number:
  claude, gemini   a command-line agent is a process: it costs processor threads and committed memory, and the
                   account's own rate limit, which is not visible from here
  local            a model in Ollama: one request per slot. Ollama gives a loaded model OLLAMA_NUM_PARALLEL slots
                   (one unless it was started with more), and every slot is another context window in graphics
                   memory
  total            agents of every kind together

The quick probe (memory, threads, the card's size) costs nothing and is always fresh. The slow probe asks Windows
which process holds how much graphics memory and how Ollama's runners were started; it starts PowerShell, so it is
cached and refreshed in the background (`watch`). Settings, in config.json under "dispatch":
  {"limits": {"total": "auto", "claude": "auto", "gemini": "auto", "local": "auto"},
   "concurrency": 4,            # the old name for limits.total; still honoured when set
   "vram_gb": 16, "vram_reserve_gb": 0.75}
A limit can also be set while the manager runs (crew.py, the Agents page): it lands in the same "limits" and
"limits_by" says who set which, so the report does not blame config.json for it.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

GB = 1024 ** 3
SLOW_TTL = 60.0                 # seconds the slow probe is trusted
SLOT_BYTES = int(0.6 * GB)      # one 8192-token context window beside the weights (measured: qwen3:14b, q8_0 cache)
SLOT_CTX = 8192
RESERVE_GB = 0.75               # graphics memory left alone: the desktop grows and shrinks
STD_MAX_AGENTS = 12
FLOW_MAX_AGENTS = 32            # hardware-scaled ceiling when Hot-RAM & Max-Agent Dispatcher Flow is enabled
OTHER_SERVERS = ("llama-server", "ollama", "lms", "lm studio", "koboldcpp", "text-generation")
KINDS = ("claude", "gemini", "local")
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # Ollama is a local service

_lock = threading.Lock()
_slow = {"at": 0.0, "val": None, "busy": False}
_watching = False


def _opt(cfg, key, default=None):
    return (cfg.get("dispatch") or {}).get(key, default)


# ---------------------------------------------------------------- the quick probe: no process is started
class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory():
    """{"ram_total", "ram_free", "commit_limit", "commit_free"} in bytes; zeros where the system does not say.
    Committed memory is what a new process is refused for, well before the RAM is gone."""
    out = {"ram_total": 0, "ram_free": 0, "commit_limit": 0, "commit_free": 0}
    try:
        if sys.platform == "win32":
            m = _MemStatus()
            m.dwLength = ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                out = {"ram_total": m.ullTotalPhys, "ram_free": m.ullAvailPhys,
                       "commit_limit": m.ullTotalPageFile, "commit_free": m.ullAvailPageFile}
        else:
            page = os.sysconf("SC_PAGE_SIZE")
            out["ram_total"] = page * os.sysconf("SC_PHYS_PAGES")
            out["ram_free"] = page * os.sysconf("SC_AVPHYS_PAGES")
            out["commit_limit"], out["commit_free"] = out["ram_total"], out["ram_free"]
    except (OSError, ValueError, AttributeError):
        pass
    return out


def cards():
    """[{"name", "bytes"}] for each graphics adapter, largest first. Windows keeps the true size in the registry
    (the WMI figure stops at 4 GB)."""
    found = []
    if sys.platform != "win32":
        return found
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            for i in range(64):
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                try:
                    with winreg.OpenKey(root, sub) as k:
                        size = winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
                        name = winreg.QueryValueEx(k, "DriverDesc")[0]
                except OSError:
                    continue
                size = int.from_bytes(size, "little") if isinstance(size, bytes) else int(size)
                if size > 0:
                    found.append({"name": str(name), "bytes": size})
    except (ImportError, OSError):
        pass
    return sorted(found, key=lambda c: -c["bytes"])


def _env_parallel():
    """OLLAMA_NUM_PARALLEL as the owner set it: this process's environment, then the user's saved one."""
    val = os.environ.get("OLLAMA_NUM_PARALLEL")
    if not val and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                val = winreg.QueryValueEx(k, "OLLAMA_NUM_PARALLEL")[0]
        except (ImportError, OSError):
            val = None
    try:
        return max(1, int(str(val).strip())) if val else None
    except ValueError:
        return None


# ---------------------------------------------------------------- the slow probe: graphics memory by process
_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ded = @{}; $sh = @{}
foreach ($s in (Get-Counter '\GPU Process Memory(*)\Dedicated Usage').CounterSamples) {
  if ($s.InstanceName -match 'pid_(\d+)_') { $ded[$Matches[1]] = [int64]$ded[$Matches[1]] + [int64]$s.CookedValue } }
foreach ($s in (Get-Counter '\GPU Process Memory(*)\Shared Usage').CounterSamples) {
  if ($s.InstanceName -match 'pid_(\d+)_') { $sh[$Matches[1]] = [int64]$sh[$Matches[1]] + [int64]$s.CookedValue } }
$card = [int64](((Get-Counter '\GPU Adapter Memory(*)\Dedicated Usage').CounterSamples |
  Measure-Object -Property CookedValue -Maximum).Maximum)
$owner = (Get-NetTCPConnection -State Listen -LocalPort __PORT__ | Select-Object -First 1).OwningProcess
$rows = @()
foreach ($p in (Get-CimInstance Win32_Process)) {
  $id = [string]$p.ProcessId
  $runner = $p.Name -like 'llama-server*'
  if ($ded[$id] -gt 20MB -or $sh[$id] -gt 20MB -or $runner) {
    $rows += [pscustomobject]@{ pid = $p.ProcessId; parent = $p.ParentProcessId; name = $p.Name
      dedicated = [int64]$ded[$id]; shared = [int64]$sh[$id]
      cmd = $(if ($runner) { $p.CommandLine } else { $null }) } } }
[pscustomobject]@{ ok = ($ded.Count -gt 0); owner = $owner; card = $card; rows = $rows } | ConvertTo-Json -Depth 4 -Compress
"""


def _ollama_port(cfg):
    try:
        return urllib.parse.urlparse(str(_opt(cfg, "ollama_url", "http://localhost:11434"))).port or 11434
    except ValueError:
        return 11434


def _run_ps(script, timeout=40):
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(p.stdout.strip() or "null")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _nvidia():
    """Total and used graphics memory from nvidia-smi, where there is one. -> (total, used) bytes or None"""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "--query-gpu=memory.total,memory.used", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = [[int(x) for x in ln.split(",")] for ln in p.stdout.strip().splitlines() if ln.strip()]
        best = max(rows, key=lambda r: r[0])
        return best[0] * 1024 * 1024, best[1] * 1024 * 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _arg(cmd, flag):
    """The value after `flag` in a command line, or None."""
    parts = str(cmd or "").split()
    for i, part in enumerate(parts[:-1]):
        if part == flag:
            return parts[i + 1]
    return None


def read_rows(raw):
    """Turn the PowerShell report into what the rest of the module uses. Pure: the tests feed it by hand.
    -> {"known", "used", "ours", "servers", "others", "spilled", "holders", "runners"}"""
    out = {"known": False, "used": 0, "ours": 0, "servers": 0, "others": 0, "spilled": 0, "holders": [],
           "runners": []}
    if not isinstance(raw, dict):
        return out
    rows = raw.get("rows") or []
    rows = [rows] if isinstance(rows, dict) else rows       # ConvertTo-Json writes a single row as an object
    owner = raw.get("owner")
    out["known"] = bool(raw.get("ok"))
    for r in rows:
        ded, shared = int(r.get("dedicated") or 0), int(r.get("shared") or 0)
        name = str(r.get("name") or "").rsplit(".", 1)[0]
        runner = name.lower().startswith("llama-server")
        mine = runner and owner is not None and r.get("parent") == owner
        out["used"] += ded
        if runner:
            np = _arg(r.get("cmd"), "-np") or _arg(r.get("cmd"), "--parallel")
            ctx = _arg(r.get("cmd"), "-c") or _arg(r.get("cmd"), "--ctx-size")
            out["runners"].append({"pid": r.get("pid"), "ours": bool(mine), "dedicated": ded, "shared": shared,
                                   "parallel": int(np) if str(np or "").isdigit() else None,
                                   "ctx": int(ctx) if str(ctx or "").isdigit() else None,
                                   "embedding": "--embedding" in str(r.get("cmd") or "")})
        if mine:
            out["ours"] += ded
            out["spilled"] += shared
        elif any(name.lower().startswith(s) for s in OTHER_SERVERS):
            out["servers"] += ded       # another model server: it holds memory now, it does not come with the PC
        else:
            out["others"] += ded
        if ded > 100 * 1024 * 1024 and not mine:
            out["holders"].append({"name": name, "pid": r.get("pid"), "bytes": ded,
                                   "server": any(name.lower().startswith(s) for s in OTHER_SERVERS)})
    out["holders"].sort(key=lambda h: -h["bytes"])
    card = int(raw.get("card") or 0)
    if card > 0:
        # The card's own figure is the truth. Summed by process, the desktop's memory is counted more than once
        # (a window's surface belongs to the program and to the compositor), so "the rest" is what is left over.
        out["used"] = card
        out["others"] = max(0, card - out["ours"] - out["servers"])
    return out


def _slow_probe(cfg):
    if sys.platform == "win32":
        got = read_rows(_run_ps(_PS.replace("__PORT__", str(_ollama_port(cfg)))))
        if got["known"]:
            return got
    nv = _nvidia()
    if nv:
        out = read_rows(None)
        out.update(known=True, used=nv[1], others=nv[1], total=nv[0])
        return out
    return read_rows(None)


def _refresh(cfg):
    try:
        val = _slow_probe(cfg)
    except Exception as e:      # a probe must never take the caller down
        print(f"capacity: the graphics memory probe failed ({e.__class__.__name__}: {e})")
        val = read_rows(None)
    with _lock:
        _slow.update(at=time.time(), val=val, busy=False)
    return val


def watch(cfg):
    """Keep the slow probe fresh in the background from now on. Called once, when the manager starts."""
    global _watching
    with _lock:
        if _watching:
            return
        _watching = True

    def loop():
        while True:
            _refresh(cfg)
            time.sleep(SLOW_TTL)

    threading.Thread(target=loop, daemon=True, name="capacity-probe").start()


def probe(cfg, fresh=False):
    """Everything known about this PC's room for agents. Never starts a process unless `fresh` is asked for:
    without it the slow part is whatever `watch` last measured (or unknown)."""
    if fresh:
        slow = _refresh(cfg)
    else:
        with _lock:
            slow = _slow["val"]
    slow = slow or read_rows(None)
    mem, gpus = memory(), cards()
    total = int(float(_opt(cfg, "vram_gb") or 0) * GB) or slow.get("total") or (gpus[0]["bytes"] if gpus else 0)
    ours = [r for r in slow["runners"] if r["ours"] and not r["embedding"] and r["parallel"]]
    if ours:
        parallel, source = min(r["parallel"] for r in ours), "how Ollama started the loaded model"
    elif _env_parallel():
        parallel, source = _env_parallel(), "OLLAMA_NUM_PARALLEL"
    else:
        parallel, source = 1, "Ollama's default"
    return {"at": time.time(), "threads": os.cpu_count() or 1, "memory": mem,
            "card": gpus[0]["name"] if gpus else None,
            "vram": {"total": total, "known": slow["known"], "used": slow["used"], "ours": slow["ours"],
                     "servers": slow["servers"], "others": slow["others"], "spilled": slow["spilled"],
                     "holders": slow["holders"][:8]},
            "ollama": {"parallel": parallel, "source": source, "runners": slow["runners"]}}


def vram_budget(cfg, p, nominal=False):
    """Bytes of graphics memory a local model may plan on, or None when the card's size is not known. What Ollama
    itself holds counts as free: it gives it up for the next model. `nominal` also counts what other model servers
    hold as free: the right figure for choosing what to install, where the moment's load should not decide."""
    v = p["vram"]
    if not v["total"]:
        return None
    reserve = int(float(_opt(cfg, "vram_reserve_gb", RESERVE_GB)) * GB)
    taken = v["others"] + (0 if nominal else v["servers"])
    return max(0, v["total"] - taken - reserve)


def model_bytes(size, slots=1, ctx=SLOT_CTX):
    """Graphics memory a model of `size` bytes on disk needs with `slots` context windows of `ctx` tokens."""
    return int(size) + int(SLOT_BYTES * max(1, int(slots)) * max(1, int(ctx)) / SLOT_CTX)


def max_flow_enabled(cfg):
    """True when Hot-RAM & Max-Agent Dispatcher Flow is enabled in `cfg['dispatch']`."""
    return bool(_opt(cfg, "max_agent_flow"))


def cpu_overflow_lanes(cfg, p=None):
    """Bounded concurrent CPU worker lanes for lightweight/read tasks while GPU VRAM slots are saturated."""
    p = p or probe(cfg)
    threads = max(2, int(p.get("threads") or 4))
    mem = p.get("memory") or {}
    ram_free_gb = (mem.get("ram_free") or 0) / GB
    if not _opt(cfg, "cpu_small_concurrent", True):
        return 0
    cap = 8 if max_flow_enabled(cfg) else 6
    div = 3 if max_flow_enabled(cfg) else 4
    by_threads = max(1, min(cap, threads // div))
    ram_step = 2.5 if max_flow_enabled(cfg) else 3.0
    by_ram = max(1, int(max(0.0, ram_free_gb - 6.0) // ram_step)) if ram_free_gb else by_threads
    return max(1, min(cap, by_threads, by_ram))


def max_limits_ceiling(cfg, p=None):
    """Upper ceiling allowed on the Agents -> Limits page for `total` and `local`."""
    p = p or probe(cfg)
    parallel = max(1, int((p.get("ollama") or {}).get("parallel") or 1))
    if not max_flow_enabled(cfg):
        return {"total": STD_MAX_AGENTS, "local": parallel}
    cpu_lanes = cpu_overflow_lanes(cfg, p)
    staged = min(8, max(4, parallel * 2))
    return {
        "total": FLOW_MAX_AGENTS,
        "local": min(FLOW_MAX_AGENTS, max(16, parallel, parallel + cpu_lanes + staged, parallel * 4)),
    }


def limits(cfg, p=None):
    """How many jobs may run at once: {"total", "claude", "gemini", "local", "why": {...}}. A number in
    config.json wins; "auto" is worked out from the probe."""
    p = p or probe(cfg)
    want = _opt(cfg, "limits") or {}
    want = want if isinstance(want, dict) else {}
    mem, why = p["memory"], {}
    flow_on = max_flow_enabled(cfg)

    def fixed(key, value):
        try:
            n = int(value)
        except (TypeError, ValueError):
            return None
        if isinstance(value, bool) or n < 1:
            return None
        by = _opt(cfg, "limits_by") or {}
        why[key] = str(by.get(key) or "set in config.json") if isinstance(by, dict) else "set in config.json"
        return n

    total = fixed("total", want.get("total"))
    if total is None:
        total = fixed("total", _opt(cfg, "concurrency"))      # the setting's old name
    if total is None:
        if flow_on:
            # Max-Agent Flow: lightweight local/CLI workers share Hot-RAM mmap pages (~1.0 GB commit & async I/O threads)
            unit = int(1.0 * GB)
            by = {"threads": max(2, int(p["threads"] * 1.5))}
            if mem["commit_limit"]:
                by["committed memory"] = int(mem["commit_free"] / unit)
                by["free RAM"] = int(mem["ram_free"] / unit)
            tight = min(by, key=by.get)
            total = max(2, min(FLOW_MAX_AGENTS, by[tight]))
            why["total"] = f"max-agent flow (ceiling {FLOW_MAX_AGENTS}, limited by {tight})"
        else:
            # An agent process, its tools and a sealed build want about two threads and 2 GB of commit each.
            by = {"threads": p["threads"] // 2}
            if mem["commit_limit"]:
                by["committed memory"] = int(mem["commit_free"] / (2 * GB))
                by["free RAM"] = int(mem["ram_free"] / (2 * GB))
            tight = min(by, key=by.get)
            total = max(2, min(STD_MAX_AGENTS, by[tight]))
            why["total"] = f"limited by {tight}"
    out = {"total": total}
    cli_caps = (("claude", 12 if flow_on else 6), ("gemini", 10 if flow_on else 4))
    for key, cap in cli_caps:
        n = fixed(key, want.get(key))
        if n is None:
            n, why[key] = min(total, cap), "auto: the account's rate limit is the real ceiling"
        out[key] = n
    n = fixed("local", want.get(key := "local"))
    if n is None:
        par = p["ollama"]["parallel"]
        if flow_on:
            cpu_l = cpu_overflow_lanes(cfg, p)
            staged = min(8, max(4, par * 2))
            n = min(total, par + cpu_l + staged)
            why["local"] = (
                f"{n} concurrent local agents ({par} GPU VRAM slots + {cpu_l} CPU lanes + {staged} Hot-RAM staged)"
            )
        else:
            n = par
            why["local"] = f"{n} slot(s) per model: {p['ollama']['source']}"
    out["local"] = n
    out["why"] = why
    return out


def suggest_parallel(cfg, p, size):
    """How many slots a model of `size` bytes could be given on this card: what OLLAMA_NUM_PARALLEL could be
    raised to for it. An estimate from the card's size; `bench` is the measurement."""
    budget = vram_budget(cfg, p, nominal=True)
    if budget is None or size <= 0:
        return None
    return max(0, min(8, int((budget - int(size)) // SLOT_BYTES)))


# ---------------------------------------------------------------- measuring: N requests at once
def _http(url, body=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


BENCH_PROMPTS = ("Explain what a mutex is.", "Describe how a hash table resolves collisions.",
                 "Explain what a TCP handshake does.", "Describe how garbage collection works.",
                 "Explain what a B-tree is used for.", "Describe how DNS resolution works.",
                 "Explain what a race condition is.", "Describe how public-key signatures work.")


def bench(cfg, levels=(1, 2, 4), tokens=96, say=print):
    """Send 1, 2, 4... requests at once to the model already loaded in Ollama and time them. It uses that model's
    own context window and keep-alive, so nothing is reloaded or evicted. -> [{"n", "wall", "tokens", "rate"}]
    When the combined rate does not rise with N, Ollama is answering one request at a time."""
    url = str(_opt(cfg, "ollama_url", "http://localhost:11434"))
    model, ctx = None, SLOT_CTX
    for m in _http(url + "/api/ps", timeout=5).get("models") or []:
        if "embed" not in m.get("name", ""):
            model, ctx = m["name"], int(m.get("context_length") or SLOT_CTX)
            break
    if not model:
        raise RuntimeError("no chat model is loaded in Ollama: load one, then measure")

    def one(prompt, n_predict, out, i):
        t0 = time.time()
        try:
            d = _http(url + "/api/chat", {
                "model": model, "stream": False, "think": False, "keep_alive": "24h",
                "options": {"num_ctx": ctx, "use_mmap": False, "num_predict": n_predict, "temperature": 0.2},
                "messages": [{"role": "user", "content": prompt + " Write about 150 words."}]})
            out[i] = {"wall": time.time() - t0, "tokens": int(d.get("eval_count") or 0)}
        except Exception as e:
            out[i] = {"wall": time.time() - t0, "tokens": 0, "error": f"{e.__class__.__name__}: {e}"}

    say(f"model {model}, context {ctx}, {tokens} tokens per request")
    one("Say hello.", 8, {}, 0)       # warm the slot so the first round is not a cold start
    rows = []
    for n in levels:
        out = {}
        threads = [threading.Thread(target=one, args=(BENCH_PROMPTS[i % len(BENCH_PROMPTS)], tokens, out, i))
                   for i in range(n)]
        t0 = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        wall = max(time.time() - t0, 1e-6)
        toks = sum(r["tokens"] for r in out.values())
        errors = [r["error"] for r in out.values() if r.get("error")]
        row = {"n": n, "wall": round(wall, 1), "tokens": toks, "rate": round(toks / wall, 1), "errors": errors}
        rows.append(row)
        say(f"  {n} at once: {row['wall']:6.1f} s, {toks:4d} tokens, {row['rate']:6.1f} tokens/s together"
            + (f"  ({len(errors)} failed: {errors[0]})" if errors else ""))
    ok = [r for r in rows if r["rate"]]
    if len({r["n"] for r in ok}) > 1:
        # The fewest at once against the best of the rest, whatever order they were asked in. The first round on
        # a slot that was never used is a cold start, so one slow round does not decide it.
        one = min(ok, key=lambda r: (r["n"], -r["rate"]))
        best = max((r for r in ok if r["n"] > one["n"]), key=lambda r: r["rate"])
        gain = best["rate"] / one["rate"]
        say("  -> " + (f"{best['n']} at once is {gain:.1f}x {one['n']} at once: Ollama is running them side by side."
                       if gain >= 1.3 else
                       "the combined rate did not rise: Ollama is answering one request at a time "
                       "(OLLAMA_NUM_PARALLEL is 1)."))
    return rows


# ---------------------------------------------------------------- the report
def _gb(n):
    return f"{n / GB:.1f} GB"


def report(cfg, p=None, lim=None):
    """The probe and the limits as lines a person reads."""
    p = p or probe(cfg, fresh=True)
    lim = lim or limits(cfg, p)
    mem, v = p["memory"], p["vram"]
    lines = [f"Processor: {p['threads']} threads",
             f"Memory: {_gb(mem['ram_free'])} of {_gb(mem['ram_total'])} RAM free; "
             f"{_gb(mem['commit_free'])} of {_gb(mem['commit_limit'])} commit free"]
    if v["total"]:
        lines.append(f"Graphics card: {p['card'] or 'unknown'}, {_gb(v['total'])}")
    else:
        lines.append("Graphics card: size unknown (set dispatch.vram_gb in config.json)")
    if v["known"]:
        lines.append(f"  in use now: {_gb(v['used'])} (Ollama {_gb(v['ours'])}, other model servers "
                     f"{_gb(v['servers'])}, everything else {_gb(v['others'])})")
        for h in v["holders"][:5]:
            lines.append(f"    {h['name']} (pid {h['pid']}): {_gb(h['bytes'])}"
                         + ("  <- another model server" if h["server"] else ""))
        if v["spilled"] > 200 * 1024 * 1024:
            free = max(0, v["total"] - v["used"])
            lines.append(f"  NOTE: {_gb(v['spilled'])} of the loaded model is in shared (system) memory, with "
                         f"{_gb(free)} of the card free. "
                         + ("The card is full, so that is the model overflowing: it will run several times slower."
                            if free < 2 * GB else
                            "With room left on the card this is usually the extra context windows and costs "
                            "little; --bench 1 tells.")
                         )
        budget = vram_budget(cfg, p)
        lines.append(f"  a local model can plan on {_gb(budget)} now, "
                     f"{_gb(vram_budget(cfg, p, nominal=True))} with the other model servers unloaded")
    elif v["total"]:
        lines.append("  what is in use is not known (no graphics memory counters on this system)")
    lines.append(f"Ollama: {p['ollama']['parallel']} request(s) at a time per model ({p['ollama']['source']})")
    lines.append("Jobs at once: " + ", ".join(f"{k} {lim[k]}" for k in ("total",) + KINDS))
    for k in ("total",) + KINDS:
        if lim["why"].get(k):
            lines.append(f"  {k}: {lim['why'][k]}")
    return lines
